"use strict";

window.RelayAudition = (() => {
  const tones = {
    "felt-piano":       [[1, .32, .13, .05], .006, .44, .12],
    "grand-piano":      [[1, .53, .31, .17, .07], .004, .62, .16],
    "electric-piano":   [[1, .21, .24, .02, .13], .012, .8, .22],
    organ:              [[1, .35, .1, .42, .08, .12], .03, 1, .87],
    "acoustic-guitar":  [[1, .7, .37, .19, .22, .11], .005, .4, .09],
    "electric-guitar":  [[1, .08, .49, .1, .27, .05, .14], .008, .66, .32],
    "electric-bass":    [[1, .5, .17, .12], .008, .49, .22],
    "synth-bass":       [[1, .63, .31, .16, .09, .05], .024, .76, .5],
    strings:            [[1, .64, .47, .38, .3, .24, .19], .17, 1, .73],
    cello:              [[1, .55, .76, .28, .19, .11], .11, 1, .8],
    brass:              [[1, .76, .64, .58, .41, .25, .17], .07, 1, .75],
    harp:               [[1, .47, .13, .05, .03], .003, .35, .08],
    "synth-pad":        [[1, .04, .44, .02, .16, .02, .09], .26, 1, .78],
    "synth-arp":        [[1, .14, .36, .11, .23], .007, .27, .16],
    "synth-lead":       [[1, .57, .34, .22, .17, .1, .09], .028, .86, .64],
    choir:              [[1, .5, .64, .13, .03, .18, .2, .06], .23, 1, .79],
    "radio-tone":       [[1, .03, .24], .008, .92, .7],
  };
  const semitones = {C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11};
  let context;
  let bus;
  let noise;
  let timer;
  let finish;
  let generation = 0;
  const waveforms = new Map();

  function stop() {
    generation += 1;
    clearTimeout(timer);
    if (bus) {
      bus.disconnect();
      bus = null;
    }
    const callback = finish;
    finish = undefined;
    callback?.();
  }

  function pitch(key) {
    const match = /^([A-G])\s*([#♯b♭]?)\s*(major|minor|maj|min|m)?$/i.exec(key.trim());
    if (!match) return {root: 62, minor: true};
    const [, name, accidental, mode] = match;
    const offset = accidental === "#" || accidental === "♯" ? 1 : accidental ? -1 : 0;
    return {root: 60 + semitones[name.toUpperCase()] + offset, minor: /^(minor|min|m)$/i.test(mode || "")};
  }

  function frequency(midi) {
    return 440 * 2 ** ((midi - 69) / 12);
  }

  function note(instrument, midi, time, length, volume, detune = 0) {
    const [harmonics, attack, decay, sustain] = tones[instrument];
    if (!waveforms.has(instrument)) {
      const parts = Float32Array.from([0, ...harmonics]);
      waveforms.set(instrument, context.createPeriodicWave(new Float32Array(parts.length), parts));
    }
    const oscillator = context.createOscillator();
    const envelope = context.createGain();
    const rise = Math.min(attack, length * .45);
    oscillator.setPeriodicWave(waveforms.get(instrument));
    oscillator.frequency.value = frequency(midi);
    oscillator.detune.value = detune;
    envelope.gain.setValueAtTime(.0001, time);
    envelope.gain.exponentialRampToValueAtTime(volume, time + rise);
    envelope.gain.exponentialRampToValueAtTime(volume * sustain, time + Math.max(rise + .005, length * decay));
    envelope.gain.exponentialRampToValueAtTime(.0001, time + length + .12);
    oscillator.connect(envelope).connect(bus);
    oscillator.start(time);
    oscillator.stop(time + length + .13);
  }

  function kick(time, strength) {
    const oscillator = context.createOscillator();
    const gain = context.createGain();
    oscillator.frequency.setValueAtTime(126, time);
    oscillator.frequency.exponentialRampToValueAtTime(44, time + .16);
    gain.gain.setValueAtTime(strength, time);
    gain.gain.exponentialRampToValueAtTime(.0001, time + .24);
    oscillator.connect(gain).connect(bus);
    oscillator.start(time);
    oscillator.stop(time + .25);
  }

  function percussion(time, isHat, strength) {
    if (!noise) {
      noise = context.createBuffer(1, context.sampleRate, context.sampleRate);
      const signal = noise.getChannelData(0);
      for (let index = 0; index < signal.length; index += 1) signal[index] = Math.random() * 2 - 1;
    }
    const source = context.createBufferSource();
    const filter = context.createBiquadFilter();
    const gain = context.createGain();
    const length = isHat ? .055 : .18;
    source.buffer = noise;
    filter.type = isHat ? "highpass" : "bandpass";
    filter.frequency.value = isHat ? 7800 : 1900;
    gain.gain.setValueAtTime(strength, time);
    gain.gain.exponentialRampToValueAtTime(.0001, time + length);
    source.connect(filter).connect(gain).connect(bus);
    source.start(time);
    source.stop(time + length);
  }

  function rhythm(start, beat, broken = false, strength = 1) {
    const kicks = broken ? [0, 1.5, 2.75, 4, 5.5, 6.75] : [0, 2, 4, 6];
    for (const count of kicks) kick(start + count * beat, .36 * strength);
    for (const count of [1, 3, 5, 7]) percussion(start + count * beat, false, .22 * strength);
    for (let count = 0; count < 8; count += .5) percussion(start + count * beat, true, .1 * strength);
  }

  function chord(instrument, notes, time, length, volume) {
    for (const midi of notes) note(instrument, midi, time, length, volume / notes.length);
  }

  function progression({root, minor}) {
    return (minor ? [[0, 3, 7], [-4, 0, 3], [-9, -5, -2], [-2, 2, 5]]
      : [[0, 4, 7], [-3, 0, 4], [-7, -3, 0], [-5, -1, 2]])
      .map((chord) => chord.map((offset) => root + offset));
  }

  function arrangement(preset, harmony, start, beat) {
    for (const [index, notes] of harmony.entries()) {
      const time = start + index * beat * 2;
      const chorus = index >= 2;
      if (preset === "choral") {
        chord("organ", notes.map((midi) => midi - 12), time, beat * 1.9, .31);
        chord("choir", notes, time + .05, beat * 1.8, chorus ? .5 : .23);
      } else if (preset === "rock") {
        chord("electric-guitar", [notes[0] - 12, notes[0] - 5, notes[0]], time, beat * 1.6, .34);
        note("electric-bass", notes[0] - 24, time, beat, .29);
        if (chorus) note("synth-lead", notes[2] + 12, time + beat / 2, beat * 1.2, .18);
      } else if (preset === "electropop") {
        chord("synth-pad", notes, time, beat * 1.9, .28);
        for (let count = 0; count < 4; count += 1) {
          note("synth-bass", notes[0] - 24, time + beat * count / 2, beat * .38, .18);
          if (chorus) note("synth-arp", notes[count % 3] + 12, time + beat * count / 2, beat * .43, .14);
        }
      } else {
        const piano = preset === "piano-pop" ? "grand-piano" : "felt-piano";
        for (const [step, midi] of notes.entries()) note(piano, midi, time + beat * step / 2, beat, .22);
        note("cello", notes[0] - 12, time, beat * 1.75, .12);
        if (chorus) chord("strings", notes, time, beat * 1.9, .27);
      }
    }
    if (preset === "rock" || preset === "electropop") rhythm(start, beat, preset === "electropop", .75);
    if (preset === "relay" || preset === "piano-pop") {
      kick(start + beat * 4, .27);
      percussion(start + beat * 5, false, .15);
      kick(start + beat * 6.5, .27);
    }
  }

  async function play(type, value, song, onFinish) {
    stop();
    const version = generation;
    context ||= new AudioContext();
    await context.resume();
    if (version !== generation) return false;
    bus = context.createGain();
    bus.gain.value = .68;
    bus.connect(context.destination);
    finish = onFinish;
    const tempo = type === "bpm" ? value : song.bpm || 112;
    const beat = 60 / Math.min(220, Math.max(40, tempo));
    const scale = pitch(type === "key" ? value : song.key || "D minor");
    const harmony = progression(scale);
    const start = context.currentTime + .045;
    let beats = 8;
    if (type === "bpm" || value === "drum-kit" || value === "breakbeat") {
      rhythm(start, beat, value === "breakbeat");
    } else if (type === "key") {
      harmony.forEach((notes, index) => {
        const time = start + beat * index * 2;
        chord("grand-piano", [notes[0] - 12, ...notes], time, beat * 1.7, .6);
        note("grand-piano", notes[2] + 12, time + beat, beat * .75, .14);
      });
    } else if (type === "arrangement") {
      arrangement(value, harmony, start, beat);
    } else {
      beats = 4;
      const intervals = [0, scale.minor ? 3 : 4, 7, 12];
      const offset = ["cello", "electric-bass", "synth-bass"].includes(value) ? -24 : 0;
      if (["organ", "strings", "synth-pad", "choir", "brass"].includes(value)) {
        chord(value, harmony[0], start, beat * 1.85, .57);
        chord(value, harmony[1], start + beat * 2, beat * 1.85, .57);
      } else {
        intervals.forEach((interval, index) => {
          note(value, scale.root + interval + offset, start + beat * index, beat * .8, .36);
        });
      }
    }
    timer = setTimeout(stop, (beats * beat + .25) * 1000);
    return true;
  }

  return {play, stop};
})();
