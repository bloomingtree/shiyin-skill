(() => {
  'use strict';

  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const SECTION_STYLES = {
    Intro: { fill: '#E1EBF7', ink: '#355C87' },
    Verse: { fill: '#E1EFE6', ink: '#2F6A56' },
    Chorus: { fill: '#FBE3D5', ink: '#B34615' },
    Bridge: { fill: '#F6EBCB', ink: '#8A6420' },
    Outro: { fill: '#E7EBE5', ink: '#536259' },
    Full: { fill: '#E7EBE5', ink: '#536259' },
    Other: { fill: '#E7EBE5', ink: '#536259' },
  };

  const KEYS_W = 64;
  const TOP_H = 18;
  const CHORD_HUES = [12, 28, 45, 68, 95, 140, 165, 188, 210, 246, 278, 320];

  function chordColor(display) {
    const match = String(display || '').match(/^([A-G])([#b]?)/);
    if (!match) return { fill: '#F1ECE0', ink: '#5C6C65' };
    const base = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 }[match[1]];
    const pc = ((base + (match[2] === '#' ? 1 : match[2] === 'b' ? -1 : 0)) + 12) % 12;
    const hue = CHORD_HUES[pc];
    return { fill: 'hsl(' + hue + ' 62% 91%)', ink: 'hsl(' + hue + ' 46% 30%)' };
  }

  const state = {
    data: null,
    notes: [],
    sections: [],
    chords: [],
    chordGroups: [],
    bars: [],
    downbeats: [],
    beats: [],
    wave: [],
    duration: 1,
    pps: 140,
    scrollX: 0,
    rowH: 12,
    topPitch: 84,
    minPitch: 48,
    maxPitch: 84,
    follow: true,
    loop: null,
    activeSection: -1,
    activeChord: null,
    activePitchKey: '',
    viewW: 0,
    viewH: 0,
    dragging: false,
  };

  const $ = (id) => document.getElementById(id);
  const els = {
    songTitle: $('songTitle'),
    badgeKey: $('badgeKey'),
    badgeBpm: $('badgeBpm'),
    badgeTs: $('badgeTs'),
    noteCount: $('noteCount'),
    rollSubtitle: $('rollSubtitle'),
    overview: $('overview'),
    ovRuler: $('ovRuler'),
    ovSections: $('ovSections'),
    ovChords: $('ovChords'),
    ovPlayhead: $('ovPlayhead'),
    ovHover: $('ovHover'),
    waveCanvas: $('waveCanvas'),
    rollWrap: $('rollWrap'),
    rollCanvas: $('rollCanvas'),
    emptyState: $('emptyState'),
    keyboard: $('keyboard'),
    audio: $('audio'),
    playBtn: $('playBtn'),
    playIcon: $('playIcon'),
    pauseIcon: $('pauseIcon'),
    curTime: $('curTime'),
    durTime: $('durTime'),
    seek: $('seek'),
    vol: $('vol'),
    followBtn: $('followBtn'),
    zoomIn: $('zoomIn'),
    zoomOut: $('zoomOut'),
    zoomLabel: $('zoomLabel'),
    secLabel: $('secLabel'),
    secIdx: $('secIdx'),
    secTime: $('secTime'),
    secChords: $('secChords'),
    chordNow: $('chordNow'),
    chordRoman: $('chordRoman'),
    loopBtn: $('loopBtn'),
    statNotes: $('statNotes'),
    statRange: $('statRange'),
    statDensity: $('statDensity'),
    statPoly: $('statPoly'),
    statTuning: $('statTuning'),
  };

  const rollCtx = els.rollCanvas.getContext('2d');
  const waveCtx = els.waveCanvas.getContext('2d');

  // ---------- 工具 ----------
  const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
  const pitchClass = (pitch) => ((pitch % 12) + 12) % 12;
  const isBlackKey = (pitch) => [1, 3, 6, 8, 10].includes(pitchClass(pitch));
  const pitchName = (pitch) => NOTE_NAMES[pitchClass(pitch)] + (Math.floor(pitch / 12) - 1);
  const fmtTime = (seconds) => {
    seconds = Math.max(0, Number(seconds) || 0);
    const m = Math.floor(seconds / 60);
    const s = Math.floor(seconds % 60);
    return m + ':' + String(s).padStart(2, '0');
  };
  const pct = (part, total) => (total > 0 ? (part / total) * 100 : 0);

  function sectionStyle(section) {
    return SECTION_STYLES[section.en] || SECTION_STYLES.Other;
  }

  function roundRect(ctx, x, y, w, h, r) {
    r = Math.min(r, Math.max(0, w) / 2, Math.max(0, h) / 2);
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  // ---------- 数据 ----------
  async function init() {
    try {
      const response = await fetch('/api/analysis', { cache: 'no-store' });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      state.data = await response.json();
    } catch (error) {
      els.songTitle.textContent = '加载失败';
      els.emptyState.hidden = false;
      els.emptyState.innerHTML = '<strong>读不到分析数据</strong><p>' + error.message + '</p>';
      return;
    }

    normalize();
    renderHeader();
    renderOverview();
    renderSide();
    buildKeyboard();
    bindEvents();
    resizeCanvases();
    updatePlayheads(0);
    updateNow(0);
    drawAll(0);
    requestAnimationFrame(tick);
  }

  function normalize() {
    const data = state.data || {};
    const source = data.source || {};
    state.duration = Number(source.duration || 0)
      || (data.chords && data.chords.length ? data.chords[data.chords.length - 1].end : 0)
      || 1;

    const track = data.tracks && data.tracks.mix ? data.tracks.mix : null;
    const rawNotes = track ? track.notes : (data.notes || []);
    state.notes = (rawNotes || [])
      .filter((note) => note && Number.isFinite(note.pitch) && Number.isFinite(note.onset))
      .map((note) => ({
        pitch: Math.round(note.pitch),
        onset: Number(note.onset),
        offset: Math.max(Number(note.onset) + 0.02, Number(note.offset) || Number(note.onset) + 0.1),
        velocity: Number(note.velocity != null ? note.velocity : 0.7),
      }))
      .sort((a, b) => a.onset - b.onset || a.pitch - b.pitch);

    state.sections = (data.sections || []).filter((section) => section.end > section.start);
    state.chords = (data.chords || []).filter((chord) => chord.display && chord.display !== 'N' && chord.end > chord.start);
    state.bars = data.bars || [];
    state.downbeats = data.downbeats || [];
    state.beats = data.beats || [];
    state.wave = data.waveform || [];

    if (state.notes.length) {
      const pitches = state.notes.map((note) => note.pitch);
      let low = Math.min(...pitches) - 2;
      let high = Math.max(...pitches) + 2;
      low -= pitchClass(low);
      high += (12 - pitchClass(high)) % 12;
      state.minPitch = clamp(low, 0, 120);
      state.maxPitch = clamp(high, state.minPitch + 12, 127);
    } else {
      state.minPitch = 48;
      state.maxPitch = 84;
    }
    state.topPitch = state.maxPitch;
    if (state.notes.length) {
      const sortedPitches = state.notes.map((note) => note.pitch).sort((a, b) => a - b);
      const median = sortedPitches[Math.floor(sortedPitches.length / 2)];
      state.topPitch = clamp(median + 12, state.minPitch + 12, state.maxPitch);
      state.scrollX = Math.max(0, state.notes[0].onset - 1);
    }
    state.rowH = state.maxPitch - state.minPitch > 60 ? 10 : 12;

    // 合并相邻同和弦，概览条更好读
    const groups = [];
    for (const chord of state.chords) {
      const last = groups[groups.length - 1];
      if (last && last.display === chord.display && Math.abs(chord.start - last.end) < 0.08) {
        last.end = chord.end;
        last.roman = last.roman || chord.roman;
      } else {
        groups.push({
          display: chord.display,
          roman: chord.roman || '',
          start: chord.start,
          end: chord.end,
        });
      }
    }
    state.chordGroups = groups;
  }

  function renderHeader() {
    const data = state.data || {};
    const source = data.source || {};
    const key = data.key || {};
    const tempo = data.tempo || {};
    const meta = data.notes_meta || {};

    els.songTitle.textContent = source.title || source.filename || '未命名歌曲';
    els.badgeKey.textContent = key.display || '调性未知';
    els.badgeBpm.textContent = tempo.bpm ? Number(tempo.bpm).toFixed(1) + ' BPM' : '速度未知';
    els.badgeTs.textContent = tempo.time_signature || '—';
    document.title = (source.title || source.filename || '识音') + ' · 本地钢琴卷帘';

    if (state.notes.length) {
      els.noteCount.textContent = state.notes.length + ' 个音符';
    } else {
      els.noteCount.textContent = '无音符';
    }
    els.rollSubtitle.textContent = meta.engine === 'basic-pitch' ? '混合音轨 · Basic Pitch' : '混合音轨';
    els.durTime.textContent = fmtTime(state.duration);

    if (!state.notes.length) {
      els.emptyState.hidden = false;
    }
  }

  function renderOverview() {
    // 时间刻度
    const steps = [5, 10, 15, 30, 60, 120, 300, 600];
    let step = steps[steps.length - 1];
    for (const candidate of steps) {
      if (state.duration / candidate <= 9) { step = candidate; break; }
    }
    els.ovRuler.innerHTML = '';
    for (let t = 0; t <= state.duration + 0.001; t += step) {
      const span = document.createElement('span');
      span.textContent = fmtTime(t);
      span.style.left = pct(t, state.duration) + '%';
      els.ovRuler.appendChild(span);
    }

    // 段落条
    els.ovSections.innerHTML = '';
    state.sections.forEach((section, index) => {
      const block = document.createElement('div');
      const style = sectionStyle(section);
      block.className = 'section-block';
      block.style.flex = Math.max(0.2, section.end - section.start) + ' 1 0%';
      block.style.background = style.fill;
      block.style.color = style.ink;
      block.textContent = section.label || section.en || '';
      block.title = (section.label || section.en) + ' · ' + fmtTime(section.start) + '–' + fmtTime(section.end);
      block.dataset.index = String(index);
      block.addEventListener('click', (event) => {
        event.stopPropagation();
        seekTo(section.start + 0.01);
      });
      els.ovSections.appendChild(block);
    });

    // 和弦条：色块 + 稀疏标签（标签层由 layoutChordLabels 计算，避免互相压字）
    els.ovChords.innerHTML = '';
    state.chordGroups.forEach((group, index) => {
      const block = document.createElement('div');
      const color = chordColor(group.display);
      block.className = 'chord-block';
      block.dataset.index = String(index);
      block.dataset.fill = color.fill;
      block.dataset.ink = color.ink;
      block.style.left = pct(group.start, state.duration) + '%';
      block.style.width = Math.max(0.35, pct(group.end - group.start, state.duration)) + '%';
      block.style.background = color.fill;
      block.title = group.display + (group.roman ? '（' + group.roman + '）' : '');
      block.addEventListener('click', (event) => {
        event.stopPropagation();
        seekTo(group.start + 0.01);
      });
      els.ovChords.appendChild(block);
    });
    const labelLayer = document.createElement('div');
    labelLayer.className = 'chord-labels';
    labelLayer.id = 'chordLabels';
    els.ovChords.appendChild(labelLayer);
    layoutChordLabels();

    drawWave();
  }

  function layoutChordLabels() {
    const layer = document.getElementById('chordLabels');
    if (!layer) return;
    const width = els.ovChords.clientWidth || 900;
    const minGapPct = (44 / width) * 100;
    layer.innerHTML = '';
    let lastLeft = -999;
    for (const group of state.chordGroups) {
      const left = pct(group.start, state.duration);
      if (left - lastLeft < minGapPct) continue;
      const span = document.createElement('span');
      span.textContent = group.display;
      span.style.left = left + '%';
      layer.appendChild(span);
      lastLeft = left;
    }
  }

  function renderSide() {
    const meta = state.data.notes_meta || {};
    const timbre = state.data.timbre || {};

    if (meta.count) {
      els.statNotes.textContent = meta.count + ' 个';
      els.statRange.textContent = pitchName(meta.pitch_min) + ' – ' + pitchName(meta.pitch_max);
      els.statDensity.textContent = Number(meta.density || 0).toFixed(1) + ' / 秒';
      els.statPoly.textContent = (meta.polyphony || 0) + ' 声部';
    } else {
      els.statNotes.textContent = '—';
      els.statRange.textContent = '—';
      els.statDensity.textContent = '—';
      els.statPoly.textContent = '—';
    }
    els.statTuning.textContent = timbre.tuning_cents != null
      ? Number(timbre.tuning_cents).toFixed(1) + ' 音分'
      : '—';
  }

  // ---------- 画布 ----------
  function resizeCanvases() {
    const dpr = window.devicePixelRatio || 1;

    const rollRect = els.rollWrap.getBoundingClientRect();
    state.viewW = rollRect.width;
    state.viewH = rollRect.height;
    els.rollCanvas.width = Math.max(1, Math.round(rollRect.width * dpr));
    els.rollCanvas.height = Math.max(1, Math.round(rollRect.height * dpr));
    rollCtx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const waveRect = els.waveCanvas.getBoundingClientRect();
    els.waveCanvas.width = Math.max(1, Math.round(waveRect.width * dpr));
    els.waveCanvas.height = Math.max(1, Math.round(waveRect.height * dpr));
    waveCtx.setTransform(dpr, 0, 0, dpr, 0, 0);

    drawWave();
  }

  function drawWave() {
    const width = els.waveCanvas.clientWidth;
    const height = els.waveCanvas.clientHeight;
    if (!width || !height) return;
    waveCtx.clearRect(0, 0, width, height);

    const peaks = state.wave;
    if (!peaks || !peaks.length) {
      waveCtx.fillStyle = '#748079';
      waveCtx.font = '11px -apple-system, "Microsoft YaHei", sans-serif';
      waveCtx.textAlign = 'center';
      waveCtx.fillText('无波形数据（重新分析会生成）', width / 2, height / 2 + 4);
      return;
    }

    const mid = height / 2;
    const barWidth = width / peaks.length;
    waveCtx.fillStyle = 'rgba(79, 135, 121, .55)';
    for (let i = 0; i < peaks.length; i += 1) {
      const value = clamp(Number(peaks[i]) || 0, 0, 1);
      const barHeight = Math.max(1, value * (height - 8));
      waveCtx.fillRect(i * barWidth, mid - barHeight / 2, Math.max(1, barWidth * 0.8), barHeight);
    }
    waveCtx.strokeStyle = 'rgba(79, 135, 121, .25)';
    waveCtx.beginPath();
    waveCtx.moveTo(0, mid);
    waveCtx.lineTo(width, mid);
    waveCtx.stroke();
  }

  function drawRoll(time) {
    if (time == null) time = els.audio.currentTime || 0;
    const width = state.viewW;
    const height = state.viewH;
    if (!width || !height) return;

    const ctx = rollCtx;
    const pps = state.pps;
    const scrollX = state.scrollX;
    const rowH = state.rowH;
    const topPitch = state.topPitch;
    const contentW = width - KEYS_W;

    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = '#FFFFFF';
    ctx.fillRect(0, 0, width, height);

    // 顶部小节号
    ctx.fillStyle = '#FAF8F2';
    ctx.fillRect(0, 0, width, TOP_H);
    ctx.strokeStyle = '#E7E4DC';
    ctx.beginPath();
    ctx.moveTo(0, TOP_H + 0.5);
    ctx.lineTo(width, TOP_H + 0.5);
    ctx.stroke();

    const endT = scrollX + contentW / pps;

    // 小节 / 拍线
    const downbeats = state.downbeats.length ? state.downbeats : [];
    ctx.font = '10px -apple-system, "Microsoft YaHei", sans-serif';
    ctx.textAlign = 'left';
    downbeats.forEach((beatTime, index) => {
      if (beatTime < scrollX - 2 || beatTime > endT + 2) return;
      const x = KEYS_W + (beatTime - scrollX) * pps;
      ctx.strokeStyle = '#E9E5DC';
      ctx.beginPath();
      ctx.moveTo(x + 0.5, TOP_H);
      ctx.lineTo(x + 0.5, height);
      ctx.stroke();
      ctx.fillStyle = '#8A948D';
      ctx.fillText(String(index + 1), x + 4, 12);
    });

    if (pps >= 70 && state.beats.length) {
      ctx.strokeStyle = '#F2EFE8';
      state.beats.forEach((beatTime) => {
        if (beatTime < scrollX - 2 || beatTime > endT + 2) return;
        const x = KEYS_W + (beatTime - scrollX) * pps;
        ctx.beginPath();
        ctx.moveTo(x + 0.5, TOP_H);
        ctx.lineTo(x + 0.5, height);
        ctx.stroke();
      });
    }

    // 行背景 + 左侧琴键
    const rows = Math.ceil((height - TOP_H) / rowH) + 1;
    for (let row = 0; row < rows; row += 1) {
      const pitch = topPitch - row;
      if (pitch < state.minPitch || pitch > state.maxPitch) break;
      const y = TOP_H + row * rowH;
      const black = isBlackKey(pitch);

      if (black) {
        ctx.fillStyle = '#F8F6F1';
        ctx.fillRect(KEYS_W, y, contentW, rowH);
      }

      ctx.fillStyle = black ? '#2A2A30' : '#FFFFFF';
      ctx.fillRect(0, y, KEYS_W, rowH);
      ctx.strokeStyle = '#E8E5DE';
      ctx.beginPath();
      ctx.moveTo(0, y + rowH + 0.5);
      ctx.lineTo(KEYS_W, y + rowH + 0.5);
      ctx.stroke();

      if (pitchClass(pitch) === 0) {
        ctx.fillStyle = black ? '#B9C6BF' : '#748079';
        ctx.font = '9px -apple-system, "Microsoft YaHei", sans-serif';
        ctx.textAlign = 'right';
        ctx.fillText(pitchName(pitch), KEYS_W - 6, y + rowH - 2);
      }
    }

    // 左侧琴键分隔线
    ctx.strokeStyle = '#DCD8CF';
    ctx.beginPath();
    ctx.moveTo(KEYS_W + 0.5, TOP_H);
    ctx.lineTo(KEYS_W + 0.5, height);
    ctx.stroke();

    // 音符
    const startT = scrollX - 0.2;
    for (const note of state.notes) {
      if (note.offset < startT || note.onset > endT) continue;
      if (note.pitch > topPitch || note.pitch < topPitch - rows) continue;
      const x = KEYS_W + (note.onset - scrollX) * pps;
      const noteWidth = Math.max(3, (note.offset - note.onset) * pps - 1);
      const y = TOP_H + (topPitch - note.pitch) * rowH;
      const alpha = 0.55 + 0.4 * clamp(note.velocity, 0, 1);
      ctx.fillStyle = 'rgba(196, 78, 26, ' + alpha.toFixed(2) + ')';
      roundRect(ctx, x + 0.5, y + 1, noteWidth, rowH - 2, 3);
      ctx.fill();
    }

    // 播放头
    const playX = KEYS_W + (time - scrollX) * pps;
    if (playX >= KEYS_W && playX <= width) {
      ctx.strokeStyle = '#C44E1A';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(playX, TOP_H);
      ctx.lineTo(playX, height);
      ctx.stroke();
      ctx.lineWidth = 1;
      ctx.fillStyle = '#C44E1A';
      ctx.beginPath();
      ctx.moveTo(playX - 4, TOP_H);
      ctx.lineTo(playX + 4, TOP_H);
      ctx.lineTo(playX, TOP_H + 7);
      ctx.closePath();
      ctx.fill();
    }

    if (!state.notes.length) {
      ctx.fillStyle = '#9AA39C';
      ctx.font = '13px -apple-system, "Microsoft YaHei", sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('没有音符数据', KEYS_W + contentW / 2, TOP_H + (height - TOP_H) / 2);
    }
  }

  function drawAll(time) {
    drawWave();
    drawRoll(time != null ? time : els.audio.currentTime || 0);
  }

  // ---------- 播放头 / 当前信息 ----------
  function updatePlayheads(time) {
    const rect = els.overview.getBoundingClientRect();
    const innerWidth = rect.width - 28;
    const x = 14 + pct(time, state.duration) / 100 * innerWidth;
    els.ovPlayhead.style.left = x + 'px';

    els.curTime.textContent = fmtTime(time);
    if (!state.dragging) {
      els.seek.value = String(Math.round(pct(time, state.duration) * 10));
    }
  }

  function updateNow(time) {
    // 段落
    let sectionIndex = -1;
    for (let i = 0; i < state.sections.length; i += 1) {
      if (time >= state.sections[i].start) sectionIndex = i;
      else break;
    }
    if (sectionIndex !== state.activeSection) {
      state.activeSection = sectionIndex;
      const section = state.sections[sectionIndex];
      if (section) {
        els.secLabel.textContent = section.label || section.en || '—';
        els.secIdx.textContent = String(sectionIndex + 1).padStart(2, '0');
        els.secTime.textContent = fmtTime(section.start) + ' – ' + fmtTime(section.end);
        els.secChords.innerHTML = '';
        (section.progression || []).slice(0, 8).forEach((chord) => {
          const chip = document.createElement('span');
          chip.textContent = chord;
          els.secChords.appendChild(chip);
        });
        if (!state.loop) {
          els.loopBtn.classList.remove('on');
          els.loopBtn.textContent = '↻ 循环这一段';
        }
      }
      [...els.ovSections.children].forEach((block, index) => {
        block.classList.toggle('active', index === sectionIndex);
      });
    }

    // 和弦
    let chord = null;
    for (const group of state.chordGroups) {
      if (time >= group.start && time < group.end) { chord = group; break; }
    }
    if (chord !== state.activeChord) {
      state.activeChord = chord;
      els.chordNow.textContent = chord ? chord.display : '—';
      els.chordRoman.textContent = chord && chord.roman ? '级数 ' + chord.roman : '—';
      const activeIndex = chord ? state.chordGroups.indexOf(chord) : -1;
      [...els.ovChords.children].forEach((block) => {
        const isCurrent = Number(block.dataset.index) === activeIndex;
        block.classList.toggle('current', isCurrent);
        block.style.background = isCurrent ? '#FFF0E6' : block.dataset.fill;
        block.style.color = isCurrent ? '#C44E1A' : block.dataset.ink;
      });
    }

    // 键盘高亮
    const active = new Set();
    for (const note of state.notes) {
      if (note.onset > time) break;
      if (note.offset >= time) active.add(note.pitch);
    }
    const key = [...active].sort((a, b) => a - b).join(',');
    if (key !== state.activePitchKey) {
      state.activePitchKey = key;
      els.keyboard.querySelectorAll('[data-pitch]').forEach((element) => {
        element.classList.toggle('on', active.has(Number(element.dataset.pitch)));
      });
    }
  }

  // ---------- 键盘 ----------
  function buildKeyboard() {
    els.keyboard.innerHTML = '';
    const noteRange = state.maxPitch - state.minPitch;
    let start = Math.floor((state.minPitch + state.maxPitch) / 2 / 12) * 12 - 12;
    start = clamp(start, 12, 96);
    const octaves = noteRange > 30 ? 3 : 2;
    const pitches = [];
    for (let pitch = start; pitch < start + octaves * 12 + 1; pitch += 1) pitches.push(pitch);

    const whites = pitches.filter((pitch) => !isBlackKey(pitch));
    const whiteWidth = 100 / whites.length;

    whites.forEach((pitch, index) => {
      const key = document.createElement('button');
      key.type = 'button';
      key.className = 'key-white';
      key.dataset.pitch = String(pitch);
      key.style.left = index * whiteWidth + '%';
      key.style.width = whiteWidth + '%';
      if (pitchClass(pitch) === 0) key.textContent = pitchName(pitch);
      key.addEventListener('click', () => playTone(pitch));
      els.keyboard.appendChild(key);
    });

    pitches.filter((pitch) => isBlackKey(pitch)).forEach((pitch) => {
      const whiteBefore = whites.filter((white) => white < pitch).length;
      const key = document.createElement('button');
      key.type = 'button';
      key.className = 'key-black';
      key.dataset.pitch = String(pitch);
      key.style.left = (whiteBefore * whiteWidth - whiteWidth * 0.3) + '%';
      key.style.width = whiteWidth * 0.6 + '%';
      key.addEventListener('click', () => playTone(pitch));
      els.keyboard.appendChild(key);
    });
  }

  let audioContext = null;
  function playTone(pitch) {
    try {
      if (!audioContext) audioContext = new (window.AudioContext || window.webkitAudioContext)();
      if (audioContext.state === 'suspended') audioContext.resume();
      const now = audioContext.currentTime;
      const oscillator = audioContext.createOscillator();
      const gain = audioContext.createGain();
      oscillator.type = 'triangle';
      oscillator.frequency.value = 440 * Math.pow(2, (pitch - 69) / 12);
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.exponentialRampToValueAtTime(0.18, now + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.45);
      oscillator.connect(gain);
      gain.connect(audioContext.destination);
      oscillator.start(now);
      oscillator.stop(now + 0.5);
    } catch (error) { /* 忽略音频上下文失败 */ }
  }

  // ---------- 交互 ----------
  function ensureVisible(time) {
    const windowSeconds = (state.viewW - KEYS_W) / state.pps;
    if (!windowSeconds) return;
    if (time < state.scrollX + 0.2 || time > state.scrollX + windowSeconds * 0.9) {
      state.scrollX = clamp(
        time - windowSeconds * 0.35,
        0,
        Math.max(0, state.duration - windowSeconds * 0.3)
      );
    }
  }

  function seekTo(time) {
    const target = clamp(time, 0, Math.max(0, state.duration - 0.02));
    els.audio.currentTime = target;
    ensureVisible(target);
    updatePlayheads(target);
    updateNow(target);
    drawRoll(target);
  }

  function zoomBy(factor) {
    const time = els.audio.currentTime || 0;
    const contentW = state.viewW - KEYS_W;
    const windowSeconds = contentW / state.pps;
    const relative = clamp((time - state.scrollX) / windowSeconds, 0, 1);
    state.pps = clamp(state.pps * factor, 40, 480);
    state.scrollX = Math.max(0, time - relative * (contentW / state.pps));
    els.zoomLabel.textContent = Math.round((state.pps / 140) * 100) + '%';
    drawRoll(time);
  }

  function togglePlay() {
    const audio = els.audio;
    if (audio.paused) {
      audio.play().catch(() => {});
    } else {
      audio.pause();
    }
  }

  function updatePlayIcon() {
    const paused = els.audio.paused;
    els.playIcon.hidden = !paused;
    els.pauseIcon.hidden = paused;
    els.playBtn.setAttribute('aria-label', paused ? '播放' : '暂停');
  }

  function bindEvents() {
    els.audio.src = '/audio';
    els.audio.volume = 0.8;

    els.audio.addEventListener('play', updatePlayIcon);
    els.audio.addEventListener('pause', updatePlayIcon);
    els.audio.addEventListener('ended', updatePlayIcon);
    els.audio.addEventListener('seeked', () => {
      const time = els.audio.currentTime || 0;
      ensureVisible(time);
      updatePlayheads(time);
      updateNow(time);
      drawRoll(time);
    });
    els.audio.addEventListener('loadedmetadata', () => {
      if (Number.isFinite(els.audio.duration) && els.audio.duration > 0) {
        state.duration = els.audio.duration;
        els.durTime.textContent = fmtTime(state.duration);
      }
    });

    els.playBtn.addEventListener('click', togglePlay);

    els.seek.addEventListener('input', () => {
      const time = (Number(els.seek.value) / 10) / 100 * state.duration;
      seekTo(time);
    });

    els.vol.addEventListener('input', () => {
      els.audio.volume = Number(els.vol.value) / 100;
    });

    els.followBtn.addEventListener('click', () => {
      state.follow = !state.follow;
      els.followBtn.classList.toggle('on', state.follow);
    });

    els.zoomIn.addEventListener('click', () => zoomBy(1.25));
    els.zoomOut.addEventListener('click', () => zoomBy(0.8));

    els.loopBtn.addEventListener('click', () => {
      const section = state.sections[state.activeSection];
      if (!section) return;
      if (state.loop) {
        state.loop = null;
        els.loopBtn.classList.remove('on');
        els.loopBtn.textContent = '↻ 循环这一段';
      } else {
        state.loop = { start: section.start, end: section.end };
        els.loopBtn.classList.add('on');
        els.loopBtn.textContent = '✕ 取消循环';
      }
    });

    els.rollCanvas.addEventListener('wheel', (event) => {
      event.preventDefault();
      if (event.ctrlKey || event.metaKey) {
        zoomBy(event.deltaY < 0 ? 1.12 : 0.9);
        return;
      }
      if (event.shiftKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) {
        const delta = event.shiftKey ? event.deltaY : event.deltaX;
        state.scrollX = Math.max(0, state.scrollX + delta / state.pps);
      } else {
        const step = Math.max(1, Math.round(Math.abs(event.deltaY) / 50));
        state.topPitch = clamp(
          state.topPitch - Math.sign(event.deltaY) * step,
          state.minPitch + 2,
          state.maxPitch
        );
      }
      drawRoll();
    }, { passive: false });

    const seekFromEvent = (event) => {
      const rect = els.rollCanvas.getBoundingClientRect();
      const x = event.clientX - rect.left;
      if (x <= KEYS_W) return;
      const time = state.scrollX + (x - KEYS_W) / state.pps;
      seekTo(time);
    };

    els.rollCanvas.addEventListener('pointerdown', (event) => {
      const rect = els.rollCanvas.getBoundingClientRect();
      const x = event.clientX - rect.left;
      const y = event.clientY - rect.top;
      if (x <= KEYS_W) {
        if (y > TOP_H) {
          const pitch = state.topPitch - Math.floor((y - TOP_H) / state.rowH);
          playTone(pitch);
        }
        return;
      }
      state.dragging = true;
      els.rollCanvas.setPointerCapture(event.pointerId);
      seekFromEvent(event);
    });

    els.rollCanvas.addEventListener('pointermove', (event) => {
      if (!state.dragging) return;
      seekFromEvent(event);
    });

    const endDrag = (event) => {
      state.dragging = false;
      if (els.rollCanvas.hasPointerCapture && els.rollCanvas.hasPointerCapture(event.pointerId)) {
        els.rollCanvas.releasePointerCapture(event.pointerId);
      }
    };
    els.rollCanvas.addEventListener('pointerup', endDrag);
    els.rollCanvas.addEventListener('pointercancel', endDrag);

    els.overview.addEventListener('click', (event) => {
      if (event.target.closest('.section-block') || event.target.closest('.chord-block')) return;
      const rect = els.overview.getBoundingClientRect();
      const x = event.clientX - rect.left - 14;
      const innerWidth = rect.width - 28;
      seekTo(clamp(x / innerWidth, 0, 1) * state.duration);
    });

    els.overview.addEventListener('mousemove', (event) => {
      const rect = els.overview.getBoundingClientRect();
      const x = event.clientX - rect.left;
      if (x < 14 || x > rect.width - 14) {
        els.ovHover.style.display = 'none';
        return;
      }
      els.ovHover.style.display = 'block';
      els.ovHover.style.left = x + 'px';
    });
    els.overview.addEventListener('mouseleave', () => {
      els.ovHover.style.display = 'none';
    });

    window.addEventListener('resize', () => {
      resizeCanvases();
      layoutChordLabels();
      drawRoll();
    });

    window.addEventListener('keydown', (event) => {
      if (event.target && ['INPUT', 'TEXTAREA'].includes(event.target.tagName)) return;
      if (event.code === 'Space') {
        event.preventDefault();
        togglePlay();
      } else if (event.key === 'ArrowRight') {
        event.preventDefault();
        seekTo((els.audio.currentTime || 0) + 5);
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault();
        seekTo((els.audio.currentTime || 0) - 5);
      } else if (event.key === 'Home') {
        event.preventDefault();
        seekTo(0);
      }
    });
  }

  // ---------- 主循环 ----------
  function tick(timestamp) {
    const audio = els.audio;
    const time = audio.currentTime || 0;

    if (state.loop && !audio.paused && time >= state.loop.end - 0.03) {
      audio.currentTime = state.loop.start;
    }

    if (state.follow && !audio.paused && state.viewW) {
      const windowSeconds = (state.viewW - KEYS_W) / state.pps;
      const relative = (time - state.scrollX) / windowSeconds;
      if (relative > 0.62) state.scrollX = Math.max(0, time - windowSeconds * 0.3);
      if (relative < -0.05) state.scrollX = Math.max(0, time - windowSeconds * 0.1);
    }

    updatePlayheads(time);
    if (timestamp - (state.lastNow || 0) > 80) {
      state.lastNow = timestamp;
      updateNow(time);
    }

    if (!audio.paused) {
      drawRoll(time);
    }

    requestAnimationFrame(tick);
  }

  init();

  // 调试/自动化钩子（只读观察用）
  window.__shiyin = state;
})();
