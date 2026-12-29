/**
 * MediSense AI — Web Audio API Buzzer & Alert Synthesizer (Offline)
 * Requires explicit browser user gesture to unlock audio playback.
 */
(function () {
  class MediSenseAudio {
    constructor() {
      this.ctx = null;
      this.enabled = false;
      this.currentPattern = "OFF";
      this._timer = null;
    }

    unlock() {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) {
        return false;
      }
      if (!this.ctx) {
        this.ctx = new AudioCtx();
      }
      if (this.ctx.state === "suspended") {
        this.ctx.resume().catch(() => {});
      }
      this.enabled = true;
      this._playTone(880, 0.09, "sine", 0.08);
      if (this.currentPattern !== "OFF" && this.currentPattern !== "ACK") {
        this.setPattern(this.currentPattern);
      }
      return true;
    }

    disable() {
      this.enabled = false;
      this._stopLoop();
    }

    _playTone(freq, durationSec, type = "square", gainVal = 0.07) {
      if (!this.enabled || !this.ctx || this.ctx.state !== "running") return;
      try {
        const osc = this.ctx.createOscillator();
        const gain = this.ctx.createGain();
        osc.type = type;
        osc.frequency.setValueAtTime(freq, this.ctx.currentTime);
        gain.gain.setValueAtTime(gainVal, this.ctx.currentTime);
        gain.gain.exponentialRampToValueAtTime(0.001, this.ctx.currentTime + durationSec);
        osc.connect(gain);
        gain.connect(this.ctx.destination);
        osc.start();
        osc.stop(this.ctx.currentTime + durationSec);
      } catch (_err) {
        // Ignore transient audio context errors
      }
    }

    _stopLoop() {
      if (this._timer) {
        clearInterval(this._timer);
        this._timer = null;
      }
    }

    setPattern(pattern) {
      const normalized = String(pattern || "OFF").toUpperCase();
      if (normalized === this.currentPattern && (this._timer || normalized === "ACK")) {
        return;
      }
      this.currentPattern = normalized;
      this._stopLoop();
      if (!this.enabled || normalized === "OFF") return;

      if (normalized === "ACK") {
        this._playTone(660, 0.1, "sine", 0.09);
        setTimeout(() => this._playTone(990, 0.14, "sine", 0.09), 110);
        return;
      }

      if (normalized === "REMINDER") {
        const beep = () => this._playTone(880, 0.18, "triangle", 0.09);
        beep();
        this._timer = setInterval(beep, 1400);
        return;
      }

      if (normalized === "FAULT") {
        const beep = () => {
          this._playTone(440, 0.16, "sawtooth", 0.06);
          setTimeout(() => this._playTone(320, 0.2, "sawtooth", 0.06), 190);
        };
        beep();
        this._timer = setInterval(beep, 1800);
        return;
      }

      if (normalized === "SOS") {
        let toggle = false;
        const siren = () => {
          toggle = !toggle;
          this._playTone(toggle ? 980 : 720, 0.24, "square", 0.08);
        };
        siren();
        this._timer = setInterval(siren, 320);
      }
    }
  }

  window.mediSenseAudio = new MediSenseAudio();
})();
