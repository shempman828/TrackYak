"""player_device.py — audio backend init, output device selection, and exclusive/bit-perfect mode handling for MusicPlayer."""

# Expects the host class to provide: self.sd, self.sf, self.available_devices,
# self.current_device, self.exclusive_mode, self._suspended_sink_name,
# self.audio_stream, self.current_file, self.playing, self.paused,
# self._position, self.error_occurred/audio_device_changed signals, and
# self.stop()/self.seek()/self.play() (transport controls).

import json
import os
from pathlib import Path
import re
import subprocess
import time

from src.foundation.config_setup import app_config
from src.foundation.logger_config import logger

# Requested PortAudio internal buffer, in seconds. This is the headroom the
# feeder thread (player_feeder.py) has to ride out a GIL stall: PortAudio's own
# C thread keeps draining this buffer to the DAC while the feeder waits for the
# GIL to run its next write(). Measured on this codebase: at "high" (~35 ms)
# two permanently GIL-pinned threads still forced ~55-60 output underflows /
# 12 s; by ~0.3 s that is down to 0-1 even under that pathological load, and
# real (bursty) GIL contention or plain CPU load never comes close. The cost is
# that pause aborts up to this much already-buffered audio and resume replays
# roughly half of it -- not perceptible, and far better than a 300 ms drone
# after hitting pause.
OUTPUT_LATENCY = 0.3


class PlayerDeviceMixin:
    """PortAudio backend lifecycle plus PipeWire/PulseAudio sink handling
    needed to grab a raw hw: device for bit-perfect (exclusive-mode) output."""

    def _initialize_audio_backend(self) -> bool:
        try:
            import sounddevice as sd
            import soundfile as sf

            self.sd = sd
            self.sf = sf
            self.available_devices = list(sd.query_devices())
            logger.info(f"Audio backend ready. {len(self.available_devices)} devices found.")
            return True
        except ImportError as exc:
            logger.error(f"Audio backend import failed: {exc}")
            self.error_occurred.emit(f"Audio library missing: {exc}. Run: pip install sounddevice soundfile")
            return False
        except (OSError, sd.PortAudioError) as exc:
            logger.error(f"Audio backend init error: {exc}")
            self.error_occurred.emit(f"Audio system error: {exc}")
            return False

    def _load_saved_output_device(self):
        """Restore the output device saved in config, if it still exists.

        Runs once at startup, after `available_devices` has been populated,
        so a stale index (device unplugged/renumbered since last run) is
        detected here rather than surfacing as a failed stream open later.
        """
        saved = app_config.get_output_device()
        if not saved or saved == "default":
            return
        try:
            saved_id = int(saved)
        except ValueError:
            return
        if 0 <= saved_id < len(self.available_devices):
            self.current_device = saved_id
        else:
            logger.warning(f"Saved output device index {saved_id} no longer exists; using system default.")

    @staticmethod
    def is_direct_output_device(name: str) -> bool:
        """Best-effort check for whether a PortAudio device name is a raw
        ALSA hardware device (e.g. "...(hw:1,0)") as opposed to a shared/
        resampling virtual device (pulse, pipewire, default, sysdefault,
        dmix, ...). Only raw hw devices can be opened bit-perfect —
        anything else is mixed/resampled by the sound server first.
        """
        lname = name.lower()
        if any(token in lname for token in ("pulse", "pipewire", "sysdefault", "default", "dmix", "jack")):
            return False
        return "hw:" in lname

    def _resolve_exclusive_target(self, device):
        """Resolve `device` to its ALSA (card, dev) hw ids plus the name of
        the PipeWire/PulseAudio sink backing it, if any."""
        # PortAudio enumerates PCMs once at startup; a hw: node PipeWire
        # already has open (e.g. the desktop's default output) fails that
        # probe and is silently dropped from the list, so the device the
        # user wants for bit-perfect output may not be selectable/visible at
        # all. This looks it up directly from PipeWire's sink properties
        # instead, which also lets the caller suspend that sink to free the
        # hw node. Returns ((card, dev), sink_name); either half is None if
        # not resolvable (pactl unavailable, no PipeWire sink involved, or
        # not a hw: device).
        sink_name = None
        hw_ids = None

        # `device` is normally an already-resolved PortAudio index by the time
        # this is called (`_get_device_config` resolves None -> sd.default.device
        # before returning), so "no explicit device" shows up as an index whose
        # *name* is one of ALSA's virtual default aliases, not as None itself.
        device_name = None
        if device is not None and device != "":
            try:
                device_name = self.available_devices[device]["name"]
            except (IndexError, TypeError):
                return None, None

        is_default_alias = device is None or device == "" or (device_name is not None and device_name.strip().lower() in ("default", "pulse", "pipewire", "sysdefault"))

        if is_default_alias:
            try:
                result = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True, timeout=2, check=True)
                sink_name = result.stdout.strip() or None
            except (subprocess.SubprocessError, OSError) as exc:
                logger.debug(f"pactl get-default-sink failed: {exc}")
                return None, None
            if sink_name is None:
                return None, None
        else:
            match = re.search(r"hw:(\d+),(\d+)", device_name)
            if match:
                hw_ids = (int(match.group(1)), int(match.group(2)))
            else:
                # A hw node PipeWire holds open is listed only under its sink
                # name (e.g. "alsa_output.pci-0000_0a_00.1.hdmi-surround"), so
                # the sink itself is the handle for grabbing it.
                sink_name = device_name.strip()

        sinks = self._pactl_list("sinks")
        if sinks is None:
            return None, None

        for sink in sinks:
            if sink_name is not None and sink.get("name") != sink_name:
                continue
            props = sink.get("properties", {})
            card, dev = props.get("alsa.card"), props.get("alsa.device")
            if card is None or dev is None:
                continue
            found_ids = (int(card), int(dev))
            if hw_ids is not None and found_ids != hw_ids:
                continue
            return found_ids, sink.get("name")

        return None, None

    @staticmethod
    def _pactl_list(kind: str) -> list | None:
        """Return `pactl -f json list <kind>` (sinks, sources, sink-inputs,
        source-outputs), or None if pactl is unavailable or its output can't
        be parsed."""
        try:
            result = subprocess.run(["pactl", "-f", "json", "list", kind], capture_output=True, text=True, timeout=2, check=True)
            return json.loads(result.stdout)
        except (subprocess.SubprocessError, OSError, json.JSONDecodeError) as exc:
            logger.debug(f"pactl {kind} lookup failed: {exc}")
            return None

    @staticmethod
    def _hw_node_is_open(hw_ids) -> bool:
        """True while some process still has the ALSA playback PCM
        hw:card,dev open, per /proc/asound. Returns False if that can't be
        read, so the PortAudio rescan decides instead."""
        card, dev = hw_ids
        try:
            return any(not status.read_text().startswith("closed") for status in Path(f"/proc/asound/card{card}/pcm{dev}p").glob("sub*/status"))
        except OSError:
            return False

    def _wait_for_hw_node_closed(self, hw_ids, timeout: float = 1.0) -> bool:
        """Poll until the sound server has let go of hw_ids after a suspend."""
        deadline = time.monotonic() + timeout
        while self._hw_node_is_open(hw_ids):
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        return True

    def _sink_client_names(self, sink_name: str, exclude_pid: int | None = None) -> list:
        """Apps with a stream on `sink_name` or on its monitor source (e.g.
        the level meter in GNOME Settings' Sound panel). PipeWire won't
        suspend a sink while any of these are connected. Streams owned by
        `exclude_pid` (normally this process) are left out."""
        sink = next((s for s in self._pactl_list("sinks") or [] if s.get("name") == sink_name), None)
        if sink is None:
            return []
        monitor = next((s for s in self._pactl_list("sources") or [] if s.get("name") == sink.get("monitor_source")), None)
        streams = [i for i in self._pactl_list("sink-inputs") or [] if i.get("sink") == sink.get("index")]
        if monitor is not None:
            streams += [o for o in self._pactl_list("source-outputs") or [] if o.get("source") == monitor.get("index")]
        names = []
        for stream in streams:
            props = stream.get("properties", {})
            if exclude_pid is not None and str(props.get("application.process.id")) == str(exclude_pid):
                continue
            name = props.get("application.name")
            if name and name not in names:
                names.append(name)
        return names

    def _report_exclusive_unavailable(self, sink_name: str, hw_ids) -> None:
        """Tell the user bit-perfect output couldn't be opened, naming the
        apps that hold the device when they can be found -- otherwise
        playback silently falls back to the shared sink."""
        holders = self._sink_client_names(sink_name)
        target = f"hw:{hw_ids[0]},{hw_ids[1]}"
        reason = f"{', '.join(holders)} is using {target}. Close it and try again." if holders else f"another program is using {target}."
        message = f"Bit-perfect output unavailable: {reason} Playing through the shared output instead."
        logger.warning(message)
        self.error_occurred.emit(message)
        # Remember the sink so play() can go back to bit-perfect output at a
        # later track change, once the holder has let go of it.
        self._exclusive_fallback_sink = sink_name

    def _should_retry_exclusive(self) -> bool:
        """True when an earlier track fell back to the shared output in
        exclusive mode and no other app holds that sink now, so the next
        track should reopen the stream and try for the hw node again."""
        sink_name = getattr(self, "_exclusive_fallback_sink", None)
        if not self.exclusive_mode or sink_name is None:
            return False
        holders = self._sink_client_names(sink_name, exclude_pid=os.getpid())
        if holders:
            logger.debug(f"Bit-perfect retry skipped: {', '.join(holders)} still on {sink_name}")
            return False
        logger.info(f"No other app holds {sink_name}; retrying bit-perfect output")
        return True

    def _release_kept_sink(self) -> None:
        """Resume a sink that _close_stream(keep_sink_suspended=True) left
        suspended, when the next stream does not take it back."""
        if self._suspended_sink_name is not None:
            self._suspend_sink(self._suspended_sink_name, False)
            self._suspended_sink_name = None

    def _alsa_backed_sink_names(self) -> set:
        """Names of sinks that sit directly on an ALSA hw node. In exclusive
        mode, _prepare_exclusive_device suspends such a sink and opens its hw
        node, so these count as direct devices too."""
        names = set()
        for sink in self._pactl_list("sinks") or []:
            props = sink.get("properties", {})
            if props.get("alsa.card") is not None and props.get("alsa.device") is not None and sink.get("name"):
                names.add(sink["name"])
        return names

    def _suspend_sink(self, sink_name: str, suspend: bool) -> bool:
        """Suspend (or resume) a PipeWire/PulseAudio sink via pactl so its
        underlying ALSA hw node can be grabbed directly (or given back)."""
        try:
            subprocess.run(["pactl", "suspend-sink", sink_name, "1" if suspend else "0"], capture_output=True, timeout=2, check=True)
            return True
        except (subprocess.SubprocessError, OSError) as exc:
            logger.debug(f"pactl suspend-sink {sink_name} {'1' if suspend else '0'} failed: {exc}")
            return False

    def _prepare_exclusive_device(self, device) -> int | None:
        """Try to grab the real hw:card,device node behind `device` for
        bit-perfect playback."""
        # PortAudio's ALSA backend builds its device list once at init; a
        # hw: node PipeWire has open fails that scan and never shows up,
        # even after a fresh query_devices() call. So this suspends the
        # owning PipeWire/PulseAudio sink (via _resolve_exclusive_target),
        # tears down and reinitializes the sounddevice/PortAudio session so
        # the now-free node is picked up, and returns its new device index.
        # On success, self._suspended_sink_name is set so the caller can
        # resume the sink once the stream closes. Returns None (leaving
        # nothing suspended) if the device can't be resolved to a hw: node,
        # or it's still not visible after a few retries.
        hw_ids, sink_name = self._resolve_exclusive_target(device)
        if hw_ids is None or sink_name is None or self._suspended_sink_name not in (None, sink_name):
            # A sink kept suspended across the last stream close (see
            # _close_stream) that this stream will not use goes back to the
            # sound server.
            self._release_kept_sink()
        if hw_ids is None or sink_name is None:
            return None

        if self._suspended_sink_name == sink_name:
            # Still suspended from the previous exclusive stream (format
            # change): no other app had a chance to grab the node, so skip
            # the suspend and go straight to the rescan.
            pass
        elif not self._suspend_sink(sink_name, True):
            self._report_exclusive_unavailable(sink_name, hw_ids)
            return None
        self._suspended_sink_name = sink_name

        # pactl reports success even when PipeWire keeps the node running
        # because a client still has a stream on the sink or its monitor, so
        # check that the hw node really closed before rescanning for it.
        if not self._wait_for_hw_node_closed(hw_ids):
            self._suspend_sink(sink_name, False)
            self._suspended_sink_name = None
            self._report_exclusive_unavailable(sink_name, hw_ids)
            return None

        stream_exceptions = (OSError, RuntimeError)
        if hasattr(self, "sd") and hasattr(self.sd, "PortAudioError"):
            stream_exceptions += (self.sd.PortAudioError,)

        target = f"hw:{hw_ids[0]},{hw_ids[1]}"
        for _attempt in range(5):
            time.sleep(0.15)
            try:
                self.sd._terminate()
                self.sd._initialize()
                self.available_devices = list(self.sd.query_devices())
            except stream_exceptions as exc:
                logger.debug(f"PortAudio re-init failed: {exc}")
                continue
            for i, d in enumerate(self.available_devices):
                if target in d["name"]:
                    # The re-init renumbers devices, so the old index may now
                    # name a different device; follow the hw node instead.
                    self.current_device = i
                    return i

        # Couldn't grab it — undo the suspend so we don't leave the sink
        # (and the user's system audio) stuck.
        self._suspend_sink(sink_name, False)
        self._suspended_sink_name = None
        self._report_exclusive_unavailable(sink_name, hw_ids)
        return None

    def _get_device_config(self) -> dict:
        device_exceptions = (OSError, IndexError, TypeError)
        if hasattr(self, "sd") and hasattr(self.sd, "PortAudioError"):
            device_exceptions += (self.sd.PortAudioError,)
        try:
            # An empty string ("Default Output Device" in the settings UI) or None
            # both mean "use the system default" — PortAudio treats an empty-string
            # device name as a substring match against every device, which raises
            # "Multiple output devices found for ''" when there's more than one.
            if self.current_device is None or self.current_device == "":
                info = self.sd.default.device
                if info is not None:
                    self.current_device = info[1]

            if self.exclusive_mode and self.current_device is not None:
                # Bit-perfect output is about grabbing the raw hw: node so
                # PipeWire/PulseAudio can't resample or mix it — it has nothing
                # to do with minimizing latency. A generous internal buffer
                # (OUTPUT_LATENCY) is what lets the feeder ride out GIL stalls.
                return {"device": self.current_device, "latency": OUTPUT_LATENCY}

            return {"device": self.current_device, "latency": OUTPUT_LATENCY, "clip_off": True}
        except device_exceptions as exc:
            logger.warning(f"Could not determine device config: {exc}")
            return {"device": None, "latency": OUTPUT_LATENCY}

    def _close_stream(self, keep_sink_suspended: bool = False) -> bool:
        """Tear down the audio stream. Returns False (and leaves
        self.audio_stream untouched) if the feeder thread is still stuck and
        alive -- it owns start/stop/write/abort on that stream for as long as
        it's running (see player_feeder.py), so stopping/closing the stream
        out from under it here would race a real thread that may still be
        calling into PortAudio, which is not safe to do concurrently and can
        crash the process. The stuck feeder's own teardown (its `finally`
        block) will stop the stream itself once it finally unblocks and sees
        _feeder_stop set; the next call to _close_stream() (next play()/stop()/
        cleanup()) will then find it no longer alive and finish the job.

        With keep_sink_suspended, a sink suspended for exclusive mode stays
        suspended. play() uses this when it reopens the stream for a format
        change: if the sink were resumed for that short gap, another app
        (e.g. speech-dispatcher) could connect to it and keep the hw node
        open, so the new stream would lose bit-perfect output.
        """
        self._stop_feeder_thread()
        if self._feeder_thread is not None and self._feeder_thread.is_alive():
            logger.warning("_close_stream(): feeder thread still stuck; leaving the stream in place instead of closing it out from under it")
            return False
        if self.audio_stream is not None:
            stream_exceptions = (OSError, RuntimeError)
            if hasattr(self, "sd") and hasattr(self.sd, "PortAudioError"):
                stream_exceptions += (self.sd.PortAudioError,)
            try:
                self.audio_stream.stop()
                self.audio_stream.close()
            except stream_exceptions as exc:
                logger.debug(f"audio stream stop/close failed: {exc}")
            finally:
                self.audio_stream = None
        self._resume_gc()
        if not keep_sink_suspended:
            self._release_kept_sink()
        return True

    def _restart_playback_if_active(self):
        if self.current_file and (self.playing or self.paused):
            saved_pos = self._position
            was_playing = self.playing and not self.paused
            self.stop()
            self.seek(saved_pos)
            if was_playing:
                self.play()

    def set_audio_device(self, device_name: str):
        if device_name == self.current_device:
            return
        self.current_device = device_name
        self.audio_device_changed.emit(device_name)
        self._restart_playback_if_active()

    def set_exclusive_mode(self, enabled: bool):
        if enabled == self.exclusive_mode:
            return
        self.exclusive_mode = enabled
        self._exclusive_fallback_sink = None
        self._restart_playback_if_active()

    def get_audio_devices(self) -> list:
        alsa_sinks = self._alsa_backed_sink_names()
        try:
            return [
                {"id": i, "name": d["name"], "default": d.get("default", False), "direct": self.is_direct_output_device(d["name"]) or d["name"] in alsa_sinks}
                for i, d in enumerate(self.available_devices)
                if d["max_output_channels"] > 0
            ]
        except (KeyError, TypeError, AttributeError) as exc:
            logger.error(f"get_audio_devices error: {exc}")
            return []
