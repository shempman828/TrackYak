"""
player_transport.py — playback transport controls (play/pause/stop/seek/
next/previous) for MusicPlayer.

Expects the host class to provide: self.sd, self.audio_stream, self.current_*
track state, self._reader_lock/_buffer_lock and reader-thread controls (see
PlayerReaderMixin), self._get_device_config/_prepare_exclusive_device (see
PlayerDeviceMixin), self.queue_manager, self._position_timer, and the
state_changed/error_occurred signals.
"""

from pathlib import Path
import time

from src.foundation.logger_config import logger
from src.player.engine.player_device import OUTPUT_LATENCY
from src.player.engine.player_position import PLAY_COUNT_THRESHOLD
from src.player.engine.player_reader import READER_LOCK_TIMEOUT

RESTART_THRESHOLD_MS = 10_000

# PortAudio stream block size. 0 = let PortAudio choose its own period for the
# blocking write() path. Do NOT pin it to the reader's decode chunk size
# (16384): the feeder already slices its writes (FEEDER_WRITE_BLOCKSIZE) so
# stop/pause/seek stay responsive, and a large PortAudio period only adds
# latency with no benefit here.
STREAM_BLOCKSIZE = 0


class PlayerTransportMixin:
    """Play/pause/stop/seek and track-advance controls."""

    def play(self):
        logger.debug(f"play() ENTER at {time.time():.3f}")
        if self.sd is None and not self._initialize_audio_backend():
            self.error_occurred.emit("Audio backend not available.")
            return

        if self.current_file is None or self._sf_reader is None:
            track = self.queue_manager.get_current_track()
            if track:
                if not self.load_track(Path(track.track_file_path)):
                    return
            else:
                self.error_occurred.emit("Queue is empty.")
                return

        self._has_reached_threshold = False
        self._play_count_recorded = False

        try:
            if self.paused and self.audio_stream is not None:
                # Clear the end-of-stream flag, exactly like the two branches
                # below. load_track() sets _finish_pending (to stop the old
                # track's feeder double-firing track-finished); loading a new
                # track while the player is paused and then hitting play lands
                # here, and without this clear the flag stays set for the whole
                # new track -- so _emit_track_finished_once() is suppressed when
                # it ends, auto-advance never fires, and the feeder just writes
                # silence (logged as a storm of "buffer underrun" warnings)
                # until the user manually skips.
                self._finish_pending.clear()
                self.paused = False
                self.playing = True
                self.wake_feeder()
                self.state_changed.emit("playing")
                self._position_timer.start()
                logger.info("Playback resumed")
                return

            # ── Reuse existing stream if sample rate and channels match ──────────
            # Exception: after an exclusive-mode fallback to the shared output,
            # reopen the stream to get the hw node back once it is free.
            retry_exclusive = self.audio_stream is not None and self._should_retry_exclusive()
            if not retry_exclusive and self.audio_stream is not None and self.audio_stream.samplerate == self.current_sample_rate and self.audio_stream.channels == self.current_channels:
                # Stream already open and compatible — clear finish flag and go.
                # The reader thread was already started by load_track(), so the
                # buffer is being filled; the feeder thread is still running
                # from when this stream was opened and follows the ring buffer
                # through the track change on its own.
                self._finish_pending.clear()
                self.playing = True
                self.paused = False
                self.wake_feeder()
                self.state_changed.emit("playing")
                self._position_timer.start()
                logger.info(f"Playback continued on existing stream: {self.current_file.name}")
                logger.debug(f"play() EXIT at {time.time():.3f}")
                return

            # ── Open a new stream (first play, or sample rate/channel count changed) ─
            if not self._close_stream(keep_sink_suspended=self.exclusive_mode):
                # Old feeder thread is still stuck holding the previous stream
                # (see _close_stream()) -- opening a second one now would leave
                # it unfed (silence) at best and race the stuck feeder's own
                # teardown at worst. Bail out; the caller can retry play().
                self.error_occurred.emit("Audio device busy (previous stream still shutting down); try again in a moment.")
                return
            self._stream_generation += 1
            self._finish_pending.clear()

            device_config = self._get_device_config()

            def _open_stream(device):
                # No callback: the feeder thread (player_feeder.py) drives this
                # stream with blocking write() calls, keeping all Python off
                # PortAudio's real-time thread.
                stream = self.sd.OutputStream(
                    samplerate=self.current_sample_rate,
                    channels=self.current_channels,
                    dtype="float32",
                    device=device,
                    latency=device_config.get("latency", OUTPUT_LATENCY),
                    blocksize=STREAM_BLOCKSIZE,
                )
                stream.start()
                return stream

            open_device = device_config["device"]
            open_attempts = 1
            opened_exclusive_device = False
            if self.exclusive_mode:
                grabbed_index = self._prepare_exclusive_device(open_device)
                if grabbed_index is not None:
                    open_device = grabbed_index
                    open_attempts = 3
                    opened_exclusive_device = True
            else:
                self._release_kept_sink()

            try:
                last_exc = None
                for attempt in range(open_attempts):
                    try:
                        self.audio_stream = _open_stream(open_device)
                        last_exc = None
                        break
                    except (self.sd.PortAudioError, OSError, ValueError) as exc:
                        last_exc = exc
                        if attempt < open_attempts - 1:
                            time.sleep(0.1)
                if last_exc is not None:
                    raise last_exc
            except (self.sd.PortAudioError, OSError, ValueError) as exc:
                opened_exclusive_device = False
                if self._suspended_sink_name is not None:
                    if self.exclusive_mode:
                        self._exclusive_fallback_sink = self._suspended_sink_name
                    self._release_kept_sink()
                if device_config["device"] is not None:
                    # The configured/previous device likely disconnected mid-session,
                    # or (in exclusive mode) a raw hw: device is already claimed by
                    # PipeWire/PulseAudio (e.g. PortAudio "Device unavailable"). Fall
                    # back to the system default so playback still works, but surface
                    # it — this used to fail silently except for a log line.
                    logger.warning(f"Output device unavailable ({exc}); falling back to default device")
                    if self.exclusive_mode:
                        self.error_occurred.emit(
                            "Bit-perfect device unavailable (likely in use by "
                            "PulseAudio/PipeWire) — falling back to the default "
                            "output. Close other apps using the device, or select "
                            "a different one, and try again."
                        )
                    else:
                        self.error_occurred.emit(f"Output device unavailable ({exc}); falling back to the default device.")
                    self.current_device = None
                    fallback_config = self._get_device_config()
                    self.audio_stream = _open_stream(fallback_config["device"])
                else:
                    raise
            if opened_exclusive_device:
                if self._exclusive_fallback_sink is not None:
                    logger.info("Bit-perfect output restored")
                    self._exclusive_fallback_sink = None
                self._request_exclusive_realtime_priority()
            # Automatic cyclic GC is stop-the-world -- it freezes the feeder
            # thread (and PortAudio's own thread) for the whole sweep, which
            # can still blow a write() deadline. Hold it off until the stream
            # closes -- see _suspend_gc_during_playback().
            self._suspend_gc_during_playback()
            self._start_reader_thread()
            self._start_feeder_thread()

            self.playing = True
            self.paused = False
            self.state_changed.emit("playing")
            self._position_timer.start()
            logger.info(f"Playback started: {self.current_file.name}")
            logger.debug(f"play() EXIT at {time.time():.3f}")

        except (OSError, RuntimeError, self.sd.PortAudioError) as exc:
            msg = f"Playback error: {exc}"
            logger.error(msg)
            self.error_occurred.emit(msg)
            self.playing = False

    def pause(self):
        """Pause playback. The feeder thread sees self.paused, stops the output
        stream (draining PortAudio's short internal buffer, no sample loss) and
        parks until play() wakes it. self._frames_played stops advancing on its
        own, so the position freezes."""
        if self.playing and not self.paused:
            self.paused = True
            self.state_changed.emit("paused")
            self._position_timer.stop()
            self._collect_gc_if_paused()
            logger.debug("Playback paused")

    def stop(self):
        """Stop playback and reset to the beginning."""
        self.playing = False
        self.paused = False
        self._finish_pending.set()
        self._position_timer.stop()
        self._has_reached_threshold = False
        self._play_count_recorded = False
        # Stop the feeder before touching the reader/buffer/stream it draws on.
        self._stop_feeder_thread()
        # Reset the reader cursor to the beginning of the track
        self._stop_reader_thread()
        if self._reader_lock.acquire(timeout=READER_LOCK_TIMEOUT):
            try:
                if self._sf_reader is not None:
                    try:
                        self._sf_reader.seek(0)
                        self._current_frame = 0
                    except (OSError, self.sf.LibsndfileError) as e:
                        logger.debug(f"Could not seek reader to 0 on stop: {e}")
            finally:
                self._reader_lock.release()
        else:
            logger.warning("stop(): reader lock busy (reader thread likely stuck on slow I/O); skipping cursor reset")
        self._frames_played = 0
        with self._buffer_lock:
            self._audio_buffer.clear()
            self._buffer_epoch += 1
            self._final_chunk_seen = False
        self._position = 0
        # Close the stream so play() opens a fresh one from frame 0. If the
        # feeder is still stuck, _close_stream() leaves it in place rather
        # than closing it out from under that thread -- its own teardown will
        # finish the job once it unblocks.
        if not self._close_stream():
            logger.warning("stop(): feeder thread still stuck; stream will close once it unblocks")
        self.state_changed.emit("stopped")
        logger.debug("Playback stopped")

    def toggle_play_pause(self):
        if self.paused:
            self.play()
        elif self.playing:
            self.pause()
        else:
            self.play()

    def play_next(self):
        logger.debug(f"play_next ENTER {time.time()}")
        if self._is_advancing:
            return
        self._is_advancing = True
        try:
            logger.info("Advancing to next track...")
            self.queue_manager.advance_queue()
            track = self.queue_manager.get_current_track()
            if track:
                if self.load_track(Path(track.track_file_path)):
                    self.play()
                else:
                    self._is_advancing = False
            else:
                self.stop()
        except (TypeError, RuntimeError) as exc:
            logger.error(f"play_next error: {exc}")
        finally:
            self._is_advancing = False

    def play_previous(self):
        """Go to the previous track, or restart the current one."""
        if self._is_advancing:
            return

        self._is_advancing = True
        try:
            # If we're more than 3 seconds in, just restart the current track.
            if self._position > RESTART_THRESHOLD_MS and self.current_file is not None:
                logger.info("play_previous: restarting current track")
                self.seek(0)
                if not self.playing:
                    self.play()
                return

            # go_to_previous() pops history[-1] and inserts it at queue[0].
            # If there is no history it returns False.
            went_back = self.queue_manager.go_to_previous()
            if went_back:
                track = self.queue_manager.get_current_track()
                if track and self.load_track(Path(track.track_file_path)):
                    self.play()
                else:
                    self._is_advancing = False
            else:
                # No history — just restart.
                self.seek(0)
                if not self.playing:
                    self.play()
        except (TypeError, RuntimeError) as exc:
            logger.error(f"play_previous error: {exc}")
        finally:
            self._is_advancing = False

    def seek(self, position_ms: int):
        """Seek to position in milliseconds."""
        if self._sf_reader is None or self.current_sample_rate == 0:
            return
        try:
            target_frame = int(position_ms / 1000.0 * self.current_sample_rate)
            target_frame = max(0, min(target_frame, self._total_frames - 1))

            # Stop the reader thread so it isn't mid-read when we move the file cursor.
            self._stop_reader_thread()

            if not self._reader_lock.acquire(timeout=READER_LOCK_TIMEOUT):
                logger.warning("seek(): reader lock busy (reader thread likely stuck on slow I/O); aborting seek")
                # _stop_reader_thread() already tore down the reader thread;
                # restart it (from the unchanged position) so playback
                # doesn't stay silently stopped.
                self._start_reader_thread()
                return
            try:
                self._sf_reader.seek(target_frame)
                self._current_frame = target_frame
            finally:
                self._reader_lock.release()

            self._position = position_ms
            self._frames_played = int(position_ms / 1000.0 * self.current_sample_rate)

            if self._duration > 0 and (position_ms / self._duration) < PLAY_COUNT_THRESHOLD:
                self._has_reached_threshold = False
                self._play_count_recorded = False

            # Restart the reader thread so the buffer refills from the new position.
            self._start_reader_thread()
            # Drop whatever pre-seek audio PortAudio has already buffered so the
            # jump is heard now, not after the tail plays out.
            self.request_feeder_flush()

            logger.debug(f"Seek to {position_ms}ms (frame {target_frame})")
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            logger.error(f"Seek error: {exc}")

    def seek_forward(self):
        if self._duration > 0:
            self.seek(min(self._duration, self._position + 10_000))

    def seek_backward(self):
        if self._duration > 0:
            self.seek(max(0, self._position - 10_000))

    def set_repeat_mode(self, mode: int):
        self.repeat_mode = mode
        logger.debug(f"Repeat mode: {mode}")

    def _handle_playback_finished(self):
        """Called on the main thread when the current track ends."""
        logger.debug(f"_handle_playback_finished called at {time.time()}")
        if self.repeat_mode == 1:
            self.seek(0)
            self.play()
        else:
            self.play_next()
