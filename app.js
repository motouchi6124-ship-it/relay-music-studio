"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("song-form");
const fields = form.elements;
const player = byId("player");
const lyricPlayer = byId("lyric-player");
const voiceAuditionPlayer = byId("voice-audition-player");
const voiceProfilePlayer = byId("voice-profile-player");
const audioPlayers = [player, lyricPlayer, voiceAuditionPlayer, voiceProfilePlayer];
const activeStatuses = new Set(["queued", "loading", "running", "saving"]);
const manualNames = ["bpm", "key", "arrangement", "custom_instruments"];
const basicNames = ["title", "genre", "language", "voice", "duration", "lyrics", "seed", "engine"];
const labels = {
  genre: "장르·느낌", voice: "보컬 톤", bpm: "템포", key: "조성", duration: "최대 길이",
  instruments: "악기", custom_instruments: "추가 악기", arrangement: "편곡", lyrics: "가사", abc: "악보",
};
const draftKey = "relay-music-draft-v2";
const sidebarDirections = ["lyrics", "music"];
const suggestionLabels = {genre: "AI로 다듬기", voice: "AI로 다듬기", lyrics: "가사 수정안 받기", music: "편곡·악보 수정안 받기"};
const applyLabels = {genre: "장르·느낌에 적용", voice: "보컬 톤에 적용", lyrics: "가사에 적용", music: "곡 설정에 적용"};
const optionRows = [];
const samples = {};
const instruments = new Set();
const requests = new Set();
const pendingAssets = new Map();

let defaults;
let catalog;
let choices;
let manualAbc = "";
let loadedAbc = "";
let scoreMode = "new";
let health = {};
let activeId = "";
let playingRecord;
let voiceReferenceId = "";
let voiceAuditions = [];
let selectedAuditionId = "";
let requestingAudition = false;
let savingVoice = false;
let playingOriginal = false;
let generating = false;
let refreshing = false;
let auditioning;
let composing = false;
let observedVocal = "";
let sampledLyrics = "";
let previewVersion = 0;
let previewTimer;
let previewId = "";

form.noValidate = true;

async function api(path, payload) {
  const response = await fetch(path, payload === undefined ? undefined : {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "요청을 처리하지 못했어요.");
  return result;
}

function engineInfo(engine = fields.engine.value) {
  const fallback = {label: engine, short: engine, ready: engine === "yue2" && health.model_ready, score: engine === "yue2"};
  return health.engines?.[engine] || fallback;
}

function setupEngines(engines) {
  const select = fields.engine;
  select.replaceChildren(...Object.entries(engines || {yue2: "YuE2"}).map(([value, label]) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    return option;
  }));
}

function songPath(id) {
  return "/api/songs/" + id;
}

function setStatus(node, message, error = false) {
  node.textContent = message;
  node.classList.toggle("error", error);
}

function readSong() {
  const song = {};
  for (const name of [...basicNames, ...manualNames]) {
    const field = fields[name];
    const value = field.type === "number" ? field.valueAsNumber : field.value;
    song[name] = choices[name] ?? value;
  }
  song.seed = fields.seed.value === "" ? null : fields.seed.valueAsNumber;
  song.instruments = [...instruments];
  song.engine = song.engine || "yue2";
  song.abc = scoreMode === "new" || !engineInfo(song.engine).score ? "" : fields.abc.value;
  return song;
}

function loadStored(key) {
  try {
    return JSON.parse(localStorage.getItem(key)) || {};
  } catch {
    return {};
  }
}

function saveDraft() {
  const draft = {
    fields: Object.fromEntries(basicNames.map((name) => [name, fields[name].value])),
    manual: Object.fromEntries(manualNames.map((name) => [name, fields[name].value])),
    choices, instruments: [...instruments], manualAbc, loadedAbc, scoreMode, voiceReferenceId,
    voiceAuditionLanguage: byId("voice-audition-language").value,
    autoPreview: byId("auto-preview").checked,
    directions: Object.fromEntries(sidebarDirections.map((mode) => [mode, byId(mode + "-direction").value])),
  };
  try {
    localStorage.setItem(draftKey, JSON.stringify(draft));
  } catch {
    setStatus(byId("generate-status"), "브라우저에 초안을 저장하지 못했어요. 이 탭에서 편집은 계속할 수 있어요.", true);
  }
}

function setInstruments(ids) {
  instruments.clear();
  for (const id of ids) {
    if (Object.hasOwn(catalog, id)) instruments.add(id);
  }
}

function setScore(mode) {
  scoreMode = mode;
  fields.abc.value = mode === "loaded" ? loadedAbc : manualAbc;
}

function restoreDraft() {
  const saved = loadStored(draftKey);
  const old = saved.fields ? {} : loadStored("relay-music-draft-v1");
  choices = Object.fromEntries(manualNames.map((name) => [name, defaults[name]]));
  for (const name of basicNames) {
    fields[name].value = saved.fields?.[name] ?? old[name] ?? defaults[name] ?? "";
  }
  if (!fields.engine.value) fields.engine.value = "yue2";
  for (const name of manualNames) {
    fields[name].value = saved.manual?.[name] ?? old[name] ?? defaults[name];
    if (Object.hasOwn(saved.choices || {}, name)) choices[name] = saved.choices[name];
    else if (Object.hasOwn(old, name)) choices[name] = null;
  }
  setInstruments(saved.instruments || old.instruments || defaults.instruments);
  manualAbc = saved.manualAbc ?? old.abc ?? "";
  loadedAbc = saved.loadedAbc || "";
  setScore(saved.scoreMode || (manualAbc ? "manual" : "new"));
  voiceReferenceId = typeof saved.voiceReferenceId === "string" ? saved.voiceReferenceId : "";
  byId("voice-audition-language").value = saved.voiceAuditionLanguage || "Japanese";
  byId("auto-preview").checked = saved.autoPreview !== false;
  for (const mode of sidebarDirections) {
    byId(mode + "-direction").value = saved.directions?.[mode] || "";
  }
  sampledLyrics = fields.lyrics.value;
  observedVocal = JSON.stringify([fields.language.value, sampledLyrics]);
}

function useChoice(name, value) {
  const before = readSong()[name];
  choices[name] = value;
  if ((name === "bpm" || name === "key") && before !== readSong()[name]) setScore("new");
}

function applySong(changes) {
  const before = readSong();
  for (const name of basicNames) {
    if (Object.hasOwn(changes, name)) fields[name].value = changes[name] ?? "";
  }
  for (const name of manualNames) {
    if (Object.hasOwn(changes, name)) useChoice(name, changes[name]);
  }
  if (changes.instruments) setInstruments(changes.instruments);
  if (Object.hasOwn(changes, "abc")) {
    if (changes.abc) {
      loadedAbc = changes.abc;
      setScore("loaded");
    } else {
      setScore("new");
    }
  } else if (before.lyrics !== fields.lyrics.value || before.language !== fields.language.value) {
    setScore("new");
  }
  syncForm();
  saveDraft();
  lyricsChanged();
}

function syncForm() {
  const song = readSong();
  const arrangement = samples.arrangement.find((option) => option.value === song.arrangement);
  byId("bpm-current").textContent = (Number.isFinite(song.bpm) ? song.bpm + " BPM" : "미입력")
    + (choices.bpm === null ? " · 직접 입력" : "");
  byId("key-current").textContent = (song.key || "자동 조성") + (choices.key === null ? " · 직접 입력" : "");
  byId("arrangement-current").textContent = choices.arrangement === null
    ? "직접 입력" : arrangement?.label || (song.arrangement ? "현재 편곡" : "자동 편곡");
  byId("arrangement-detail").textContent = song.arrangement ? "적용 중 · " + song.arrangement : "";
  byId("instrument-count").textContent = instruments.size + "개 선택" + (song.custom_instruments ? " · 추가 입력" : "");
  byId("custom-instruments-current").textContent = song.custom_instruments ? "추가 적용 · " + song.custom_instruments : "";
  byId("use-listed").disabled = !song.custom_instruments;
  for (const {type, option, apply} of optionRows) {
    const selected = type === "instrument" ? instruments.has(option.value)
      : choices[type] !== null && choices[type] === option.value;
    apply.setAttribute("aria-pressed", selected);
    apply.textContent = selected ? "✓" : type === "instrument" ? "선택" : "적용";
  }
  for (const button of document.querySelectorAll("[data-manual]")) {
    button.setAttribute("aria-pressed", choices[button.dataset.manual] === null);
  }
  for (const button of document.querySelectorAll("[data-score]")) {
    button.setAttribute("aria-pressed", button.dataset.score === scoreMode);
    if (button.dataset.score === "loaded") button.disabled = !loadedAbc;
  }
  byId("score-label").textContent = scoreMode === "loaded" ? "불러온 ABC 악보" : "직접 입력한 ABC 악보";
  const engine = engineInfo(song.engine);
  byId("score-status").textContent = !engine.score ? engine.short + "는 ABC 악보를 쓰지 않아요"
    : song.abc.trim() ? (scoreMode === "loaded" ? "불러온 악보 사용" : "직접 입력 악보 사용") : "새 악보 생성";
  fields.abc.disabled = !engine.score;
  for (const button of document.querySelectorAll("[data-score]")) {
    button.disabled = !engine.score || (button.dataset.score === "loaded" && !loadedAbc);
  }
  byId("engine-hint").textContent = !engine.ready ? engine.short + " 모델 준비 중"
    : engine.license && song.engine !== "yue2" ? "라이선스 " + engine.license : "";
  const instrumental = song.language === "Instrumental";
  const mixed = song.language === "Japanese + English rap";
  byId("mixed-hint").hidden = !mixed;
  byId("lyric-tags").textContent = mixed ? "[Verse] · [Chorus] · [Rap Verse]" : "[Verse] · [Chorus] · [Bridge]";
  fields.lyrics.disabled = instrumental;
  byId("auto-preview").disabled = instrumental;
  updateButtons();
}

function updateButtons() {
  const engineReady = Boolean(engineInfo().ready);
  byId("generate").disabled = !engineReady || generating;
  byId("generate").textContent = generating ? "생성 중" : "곡 생성";
  const voiceSelect = byId("voice-reference");
  voiceSelect.disabled = fields.lyrics.disabled || voiceSelect.options.length === 1 || (!health.voice_ready && !voiceReferenceId);
  byId("voice-reference-hint").textContent = health.voice_ready
    ? "저장한 보컬이나 생성 기록의 곡을 새 곡의 기준으로 쓸 수 있어요."
    : "로컬 음색 변환 모델을 준비하고 있어요.";
  const auditionBusy = requestingAudition || voiceAuditions.some((item) => activeStatuses.has(item.status));
  byId("make-voice-audition").disabled = auditionBusy || !health.voice_ready || !health.model_ready;
  byId("make-voice-audition").textContent = auditionBusy ? "후보 생성 중" : "가창 후보 만들기";
  byId("save-voice-audition").disabled = savingVoice || !voiceAuditions.some((item) => item.id === selectedAuditionId && item.status === "done");
  byId("import-voice-profile").disabled = savingVoice || !health.voice_ready || !byId("voice-upload").files.length;
  byId("make-lyric-preview").disabled = !engineReady || fields.lyrics.disabled || !fields.lyrics.value.trim();
  for (const button of document.querySelectorAll("[data-suggest]")) {
    const mode = button.dataset.suggest;
    button.disabled = !health.openai_ready || requests.has(mode) || (mode === "lyrics" && fields.lyrics.disabled);
    button.textContent = requests.has(mode) ? "수정안 작성 중" : suggestionLabels[mode];
  }
  const pending = pendingAssets.get(playingRecord?.id);
  const hasImage = playingRecord?.has_thumbnail;
  byId("make-thumbnail").disabled = !health.openai_ready || Boolean(pending) || Boolean(hasImage);
  byId("make-thumbnail").textContent = pending === "thumbnail" ? "썸네일 생성 중" : "썸네일 만들기";
  byId("confirm-release").disabled = !hasImage || Boolean(pending) || Boolean(playingRecord?.has_release);
  byId("confirm-release").textContent = pending === "release" ? "공개용 파일 묶는 중" : "좋아, 이 곡으로 가자";
}

function showHealth() {
  byId("engine-dot").classList.toggle("ready", health.model_ready);
  const downloaded = Number(health.download_bytes || 0);
  const extra = Object.entries(health.engines || {}).filter(([name, item]) => name !== "yue2" && item.ready);
  byId("engine-status").textContent = (health.model_ready
    ? "YuE2 준비됨"
    : downloaded ? "모델 다운로드 · " + (downloaded / 1e9).toFixed(2) + " / 7.80 GB" : "YuE2 모델 준비 중")
    + (extra.length ? " · ACE-Step 준비됨" : "");
  byId("api-status").classList.toggle("ready", health.openai_ready);
  byId("api-status").textContent = health.openai_ready ? health.openai_model : "API 키 연결 필요";
  syncForm();
}

async function audition(type, option) {
  if (auditioning === option) {
    RelayAudition.stop();
    return;
  }
  RelayAudition.stop();
  for (const audio of audioPlayers) audio.pause();
  auditioning = option;
  option.listen.setAttribute("aria-pressed", "true");
  option.listen.textContent = "■";
  setStatus(byId("audition-status"), option.label + " 예시 재생 중");
  const finish = () => {
    option.listen.setAttribute("aria-pressed", "false");
    option.listen.textContent = "▶";
    if (auditioning === option) auditioning = undefined;
  };
  try {
    if (!await RelayAudition.play(type, option.sample ?? option.value, readSong(), finish)) finish();
  } catch {
    RelayAudition.stop();
    finish();
    setStatus(byId("audition-status"), "브라우저에서 예시음을 재생하지 못했어요.", true);
  }
}

function addOption(panel, type, option) {
  const row = document.createElement("div");
  row.className = "picker-row";
  const name = document.createElement("span");
  name.textContent = option.label;
  if (option.description) {
    const description = document.createElement("small");
    description.textContent = option.description;
    name.append(description);
  }
  const listen = document.createElement("button");
  listen.type = "button";
  listen.className = "quiet listen";
  listen.textContent = "▶";
  listen.setAttribute("aria-label", option.label + " 예시 듣기");
  listen.setAttribute("aria-pressed", "false");
  listen.onclick = () => audition(type, option);
  option.listen = listen;
  const apply = document.createElement("button");
  apply.type = "button";
  apply.className = "quiet choose";
  apply.setAttribute("aria-label", option.label + (type === "instrument" ? " 선택" : " 적용"));
  apply.onclick = () => {
    if (type === "instrument") {
      if (instruments.has(option.value)) instruments.delete(option.value);
      else instruments.add(option.value);
    } else {
      useChoice(type, option.value);
      if (option.instruments) setInstruments(option.instruments);
    }
    syncForm();
    saveDraft();
  };
  row.append(name, listen, apply);
  panel.append(row);
  optionRows.push({type, option, apply});
}

function setupOptions() {
  samples.bpm = [
    [72, "느린 발라드"], [90, "미드템포"], [105, "그루브 팝"], [112, "J-pop"],
    [120, "댄스 팝"], [128, "클럽 댄스"], [150, "빠른 록"], [170, "드럼앤베이스"],
  ].map(([value, description]) => ({value, label: value + " BPM", description}));
  samples.key = [
    "C major", "G major", "D major", "A major", "F major", "Bb major",
    "A minor", "D minor", "E minor", "B minor", "F# minor", "C minor",
  ].map((value) => ({value, label: value.replace("b ", "♭ ").replace("#", "♯")}));
  samples.arrangement = [
    {sample: "relay", label: "기본 편곡", description: "펠트 피아노와 첼로에서 전자 리듬으로",
      value: defaults.arrangement, instruments: defaults.instruments},
    {sample: "piano-pop", label: "피아노 J-pop", description: "가벼운 벌스에서 현악과 드럼이 들어오는 후렴",
      value: "Start with sparse acoustic grand piano and close lead. Build into a live drum backbeat and wide sustained strings in the chorus.",
      instruments: ["grand-piano", "strings", "drum-kit", "electric-bass"]},
    {sample: "rock", label: "애니송 록", description: "기타와 드럼, 후렴의 신스 리드",
      value: "Driving electric-guitar power chords with bass and live drums. Introduce a bright synth lead answering the vocal in the chorus.",
      instruments: ["electric-guitar", "electric-bass", "drum-kit", "synth-lead"]},
    {sample: "electropop", label: "일렉트로 팝", description: "신스 베이스와 패드 위에 아르페지오",
      value: "Pulsing synth bass, tight programmed percussion and airy pads. Add a fast bright synth arpeggio on the chorus downbeat.",
      instruments: ["synth-bass", "synth-pad", "synth-arp", "breakbeat"]},
    {sample: "choral", label: "오르간과 혼성합창", description: "오르간에 낮은 화음이 붙고 후렴에서 합창이 열림",
      value: "Slow-moving pipe organ chords. Begin with an intimate lead, then bring in a mixed choir singing sustained harmonies across the chorus.",
      instruments: ["organ", "choir", "strings"]},
  ];
  const basic = new Set([
    "grand-piano", "felt-piano", "electric-piano", "acoustic-guitar", "electric-guitar",
    "electric-bass", "synth-bass", "drum-kit", "breakbeat", "strings", "synth-pad", "synth-lead",
  ]);
  samples.instrument = Object.entries(catalog).map(([value, [label]]) => ({value, label}));
  for (const name of ["bpm", "key", "arrangement"]) {
    for (const option of samples[name]) addOption(byId(name + "-options"), name, option);
  }
  for (const [heading, isBasic] of [["기본 편성", true], ["색채·효과", false]]) {
    const group = document.createElement("div");
    group.className = "instrument-group";
    const title = document.createElement("h3");
    title.textContent = heading;
    group.append(title);
    for (const option of samples.instrument.filter((item) => basic.has(item.value) === isBasic)) {
      addOption(group, "instrument", option);
    }
    byId("instruments").append(group);
  }
  for (const panel of document.querySelectorAll("[data-picker]")) {
    panel.querySelector("summary").onclick = () => {
      const type = panel.dataset.picker;
      if (panel.open) {
        if (samples[type].includes(auditioning)) RelayAudition.stop();
        return;
      }
      const song = readSong();
      const active = type === "instrument" ? samples.instrument.find((option) => instruments.has(option.value))
        : samples[type].find((option) => option.value === song[type]);
      audition(type, active || samples[type][0]);
    };
  }
}

function validSettings() {
  for (const field of [fields.duration, fields.seed, ...(choices.bpm === null ? [fields.bpm] : [])]) {
    if (field.checkValidity()) continue;
    const details = field.closest("details");
    if (details) details.open = true;
    field.reportValidity();
    return false;
  }
  return true;
}

function showPreview(record) {
  const status = byId("lyric-preview-status");
  setStatus(status, record.message, record.status === "failed");
  const excerpt = byId("lyric-excerpt");
  excerpt.textContent = record.excerpt || "";
  excerpt.hidden = !record.excerpt;
  if (record.status === "done") {
    lyricPlayer.src = "/api/previews/" + record.id + "/song.wav";
    lyricPlayer.hidden = false;
  }
  if (!activeStatuses.has(record.status)) previewId = "";
}

async function pollPreview() {
  const id = previewId;
  if (!id) return;
  try {
    const record = await api("/api/previews/" + id);
    if (previewId === id) showPreview(record);
  } catch (error) {
    if (previewId === id) {
      previewId = "";
      setStatus(byId("lyric-preview-status"), error.message, true);
    }
  }
}

function lyricsChanged(force = false) {
  if (composing) return;
  const song = readSong();
  const signature = JSON.stringify([song.language, song.lyrics]);
  if (!force && signature === observedVocal) return;
  observedVocal = signature;
  const version = ++previewVersion;
  clearTimeout(previewTimer);
  previewId = "";
  lyricPlayer.pause();
  lyricPlayer.removeAttribute("src");
  lyricPlayer.load();
  lyricPlayer.hidden = true;
  byId("lyric-excerpt").hidden = true;
  const status = byId("lyric-preview-status");
  if (song.language === "Instrumental" || !song.lyrics.trim()) {
    setStatus(status, "가창 언어를 선택하고 가사를 입력하면 샘플을 만들 수 있어요.");
    return;
  }
  if (!force && !byId("auto-preview").checked) {
    setStatus(status, "현재 가사로 샘플을 만들 수 있어요.");
    return;
  }
  setStatus(status, "입력이 멈추면 바뀐 줄로 가사 샘플을 만들어요.");
  previewTimer = setTimeout(async () => {
    if (version !== previewVersion) return;
    if (!force && !byId("auto-preview").checked) {
      setStatus(status, "현재 가사로 샘플을 만들 수 있어요.");
      return;
    }
    if (!engineInfo().ready) {
      setStatus(status, engineInfo().short + "가 준비된 뒤 샘플을 만들 수 있어요.");
      return;
    }
    const current = readSong();
    setStatus(status, "가사 샘플을 요청하고 있어요.");
    try {
      const record = await api("/api/lyric-preview", {song: current, previous_lyrics: sampledLyrics});
      if (version !== previewVersion) return;
      sampledLyrics = current.lyrics;
      previewId = record.id;
      showPreview(record);
    } catch (error) {
      if (version === previewVersion) setStatus(status, error.message, true);
    }
  }, force ? 0 : 2600);
}

async function fetchScore(record) {
  if (!record.has_score) return record.song.abc || "";
  const response = await fetch(songPath(record.id) + "/score.abc");
  if (!response.ok) throw new Error("저장된 악보를 열지 못했어요.");
  return response.text();
}

async function showActualScore(record) {
  const status = byId("player-score");
  status.hidden = true;
  try {
    const abc = await fetchScore(record);
    if (playingRecord.id !== record.id || !abc) return;
    const key = /^K:\s*([^\r\n]+)/m.exec(abc)?.[1];
    const bpm = /^Q:[^\r\n]*?(\d{2,3})[ \t]*\r?$/m.exec(abc)?.[1];
    const parts = [key, bpm && bpm + " BPM"].filter(Boolean);
    if (parts.length) {
      status.textContent = "악보 기준 · " + parts.join(" · ");
      status.hidden = false;
    }
  } catch {
    // Keep the player available when the optional score is unavailable.
  }
}

function showPlayer(record) {
  if (record.status !== "done") return;
  const changed = playingRecord?.id !== record.id;
  playingRecord = record;
  const url = songPath(record.id);
  if (changed) {
    playingOriginal = false;
    byId("player-title").textContent = record.song.title;
    byId("player-length").textContent = record.actual_duration.toFixed(1) + "초";
    player.src = url + "/song.wav";
    player.hidden = false;
    byId("wav-download").href = player.src;
    byId("wav-download").download = record.song.title + ".wav";
    byId("abc-download").hidden = !record.has_score;
    byId("abc-download").href = url + "/score.abc";
    byId("abc-download").download = record.song.title + ".abc";
    byId("output-actions").hidden = false;
    byId("release-panel").hidden = false;
    byId("handoff-text").hidden = true;
    setStatus(byId("release-status"), record.has_release ? "이 버전의 공개용 묶음이 준비됐어요." : "");
    showActualScore(record);
  }
  const voiceStatus = byId("player-voice");
  voiceStatus.hidden = !record.voice_reference;
  if (record.voice_reference) {
    voiceStatus.textContent = record.voice_applied
      ? (playingOriginal ? "원래 보컬" : "기준 보컬 적용 · " + record.voice_reference.title)
      : "기준 보컬 적용에 실패해 원래 버전을 저장했어요.";
  }
  const compare = byId("voice-compare");
  compare.hidden = !record.voice_applied;
  compare.textContent = playingOriginal ? "음색 적용본 듣기" : "원래 보컬 듣기";
  compare.setAttribute("aria-pressed", playingOriginal);
  const thumbnail = byId("thumbnail");
  thumbnail.hidden = !record.has_thumbnail;
  if (record.has_thumbnail && thumbnail.getAttribute("src") !== url + "/thumbnail.png") {
    thumbnail.src = url + "/thumbnail.png";
  }
  byId("thumbnail-note").hidden = record.has_thumbnail;
  byId("make-thumbnail").hidden = record.has_thumbnail;
  byId("thumbnail-download").hidden = !record.has_thumbnail;
  byId("thumbnail-download").href = url + "/thumbnail.png";
  byId("thumbnail-download").download = record.song.title + " 썸네일.png";
  byId("release-actions").hidden = !record.has_release;
  byId("release-download").href = url + "/release.zip";
  byId("release-download").download = record.song.title + " 공개용.zip";
  updateButtons();
}

function showVoiceAudio(audio, url) {
  audio.hidden = !url;
  if (url && audio.getAttribute("src") !== url) audio.src = url;
  if (!url && audio.hasAttribute("src")) {
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
  }
}

function showSelectedVoiceProfile() {
  const profileId = voiceReferenceId.startsWith("voice:") ? voiceReferenceId.slice(6) : "";
  showVoiceAudio(voiceProfilePlayer, profileId ? "/api/voice-profiles/" + profileId + "/reference.wav" : "");
}

function renderVoiceChoices(songs, profiles) {
  const select = byId("voice-reference");
  const completed = songs.filter((record) => record.status === "done" && record.song.language !== "Instrumental");
  const options = [
    ...profiles.map((profile) => ["voice:" + profile.id, "내 보컬 · " + profile.title]),
    ...completed.map((record) => [record.id, record.song.title]),
  ];
  if (voiceReferenceId && !options.some(([id]) => id === voiceReferenceId)) {
    options.push([voiceReferenceId, "저장한 기준 보컬"]);
  }
  const signature = JSON.stringify(options);
  if (signature !== select.dataset.signature) {
    select.replaceChildren(new Option("기준 보컬 선택 안 함", ""), ...options.map(([id, title]) => new Option(title, id)));
    select.dataset.signature = signature;
  }
  if (select.value !== voiceReferenceId) select.value = voiceReferenceId;
  showSelectedVoiceProfile();
}

function renderVoiceAuditions(auditions) {
  voiceAuditions = auditions;
  const select = byId("voice-audition-select");
  const options = auditions.map((item, index) => [item.id, "후보 " + (auditions.length - index) + " · " + item.song.voice.slice(0, 48)]);
  const signature = JSON.stringify(options);
  if (signature !== select.dataset.signature) {
    select.replaceChildren(...options.map(([id, title]) => new Option(title, id)));
    select.dataset.signature = signature;
  }
  const current = auditions.find((item) => item.id === selectedAuditionId) || auditions[0];
  selectedAuditionId = current?.id || "";
  if (select.value !== selectedAuditionId) select.value = selectedAuditionId;
  byId("voice-audition-choice").hidden = !current;
  if (current) setStatus(byId("voice-audition-status"), current.message, current.status === "failed");
  showVoiceAudio(voiceAuditionPlayer, current?.status === "done"
    ? "/api/voice-auditions/" + current.id + "/reference.wav" : "");
}

async function requestVoiceAudition() {
  const tone = fields.voice.value.trim();
  const status = byId("voice-profile-status");
  if (!tone) {
    setStatus(status, "보컬 톤에 만들고 싶은 목소리를 적어 주세요.", true);
    fields.voice.focus();
    return;
  }
  requestingAudition = true;
  updateButtons();
  setStatus(status, "보컬 후보를 요청하고 있어요.");
  try {
    const item = await api("/api/voice-auditions", {tone, language: byId("voice-audition-language").value});
    selectedAuditionId = item.id;
    renderVoiceAuditions([item, ...voiceAuditions.filter((candidate) => candidate.id !== item.id)]);
    setStatus(status, "");
  } catch (error) {
    setStatus(status, error.message, true);
  } finally {
    requestingAudition = false;
    updateButtons();
  }
}

async function saveVoice(imported) {
  const name = byId("voice-profile-name");
  const status = byId("voice-profile-status");
  const title = name.value.trim();
  if (!title) {
    setStatus(status, "저장할 보컬 이름을 적어 주세요.", true);
    name.focus();
    return;
  }
  savingVoice = true;
  updateButtons();
  setStatus(status, "기준 보컬을 저장하고 있어요.");
  try {
    let profile;
    if (imported) {
      const upload = byId("voice-upload");
      const response = await fetch("/api/voice-profiles/import?" + new URLSearchParams({title}), {
        method: "POST", headers: {"Content-Type": "audio/wav"}, body: upload.files[0],
      });
      profile = await response.json();
      if (!response.ok) throw new Error(profile.error || "보컬 WAV를 저장하지 못했어요.");
      upload.value = "";
    } else {
      profile = await api("/api/voice-auditions/" + selectedAuditionId + "/save", {title});
    }
    voiceReferenceId = "voice:" + profile.id;
    saveDraft();
    showSelectedVoiceProfile();
    setStatus(status, "‘" + profile.title + "’을 저장하고 기준 보컬로 선택했어요.");
    await refresh();
  } catch (error) {
    setStatus(status, error.message, true);
  } finally {
    savingVoice = false;
    updateButtons();
  }
}

async function editRecord(record) {
  try {
    const abc = await fetchScore(record);
    applySong({...record.song, abc, custom_instruments: record.song.custom_instruments || "", engine: record.song.engine || "yue2"});
    byId("score-panel").open = Boolean(abc);
    fields.title.focus();
    setStatus(byId("generate-status"), "저장된 설정과 악보를 불러왔어요.");
  } catch (error) {
    setStatus(byId("generate-status"), error.message, true);
  }
}

function renderHistory(songs) {
  const panel = byId("songs");
  byId("song-count").textContent = songs.length ? songs.length + "곡" : "";
  const signature = JSON.stringify(songs.map((song) => [song.id, song.status, song.message, song.has_release]));
  if (panel.dataset.signature === signature) return;
  panel.dataset.signature = signature;
  if (!songs.length) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = "아직 생성 기록이 없어요.";
    panel.replaceChildren(empty);
    return;
  }
  panel.replaceChildren(...songs.map((record) => {
    const item = document.createElement("article");
    item.className = "song-item";
    const title = document.createElement("strong");
    title.textContent = record.song.title;
    const status = document.createElement("span");
    status.className = "hint";
    setStatus(status, record.has_release ? "공개용 묶음 준비됨" : record.message, record.status === "failed");
    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "quiet";
    edit.textContent = "불러와 편집";
    edit.onclick = () => editRecord(record);
    item.append(title, status, edit);
    if (record.status === "done") {
      const listen = document.createElement("button");
      listen.type = "button";
      listen.className = "quiet";
      listen.textContent = "듣기";
      listen.onclick = () => showPlayer(record);
      item.append(listen);
    }
    return item;
  }));
}

async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const [latestHealth, history, library] = await Promise.all([
      api("/api/health"), api("/api/songs"), api("/api/voice-library"), pollPreview(),
    ]);
    health = latestHealth;
    renderHistory(history.songs);
    renderVoiceChoices(history.songs, library.profiles);
    renderVoiceAuditions(library.auditions);
    const current = history.songs.find((record) => record.id === activeId);
    if (current) {
      generating = activeStatuses.has(current.status);
      setStatus(byId("generate-status"), current.message, current.status === "failed");
      if (!generating) {
        activeId = "";
        showPlayer(current);
      }
    }
    showHealth();
    const selected = playingRecord
      ? history.songs.find((record) => record.id === playingRecord.id)
      : history.songs.find((record) => record.status === "done");
    if (selected) showPlayer(selected);
  } catch (error) {
    setStatus(byId("generate-status"), error.message, true);
  } finally {
    refreshing = false;
  }
}

function directorDraft(mode) {
  if (mode === "genre" || mode === "voice") return {[mode]: fields[mode].value};
  const song = readSong();
  return mode === "music" ? song
    : Object.fromEntries(["title", "genre", "language", "lyrics"].map((name) => [name, song[name]]));
}

function showProposal(mode, result, base) {
  const panel = byId(mode + "-proposal");
  const status = byId(mode + "-director-status");
  const heading = document.createElement("p");
  heading.textContent = result.summary;
  const list = document.createElement("ul");
  const entries = Object.entries(result.changes);
  for (const [key, value] of entries) {
    const item = document.createElement("li");
    let display = value;
    if (key === "instruments") display = value.map((id) => catalog[id][0]).join(", ");
    if (key === "abc") display = "새 악보 생성";
    if (key === "lyrics" || (key === "abc" && value)) {
      const text = document.createElement("pre");
      text.textContent = value;
      item.textContent = labels[key];
      item.append(text);
    } else {
      item.textContent = labels[key] + " · " + display;
    }
    list.append(item);
  }
  const apply = document.createElement("button");
  apply.type = "button";
  apply.className = "secondary";
  apply.textContent = applyLabels[mode];
  apply.disabled = !entries.length;
  apply.onclick = () => {
    if (JSON.stringify(directorDraft(mode)) !== JSON.stringify(base)) {
      setStatus(status, "편집 내용이 바뀌었어요. 현재 설정으로 수정안을 다시 받아 주세요.", true);
      return;
    }
    applySong(result.changes);
    if (result.changes.abc) byId("score-panel").open = true;
    panel.hidden = true;
    setStatus(status, "수정안을 적용했어요.");
  };
  panel.replaceChildren(heading, list, apply);
  panel.hidden = false;
}

async function requestSuggestion(mode) {
  if (mode === "music" && !validSettings()) return;
  const status = byId(mode + "-director-status");
  const direction = byId(mode + "-direction").value.trim();
  if (!direction) {
    const missing = {genre: "원하는 장르나 분위기를 입력해 주세요.", voice: "만들고 싶은 목소리를 적어 주세요."};
    setStatus(status, missing[mode] || "바꾸고 싶은 점을 입력해 주세요.", true);
    return;
  }
  const base = directorDraft(mode);
  requests.add(mode);
  updateButtons();
  byId(mode + "-proposal").hidden = true;
  setStatus(status, "OpenAI에 수정안을 요청하고 있어요.");
  try {
    showProposal(mode, await api("/api/direct", {song: base, direction, mode}), base);
    setStatus(status, "");
  } catch (error) {
    setStatus(status, error.message, true);
  } finally {
    requests.delete(mode);
    updateButtons();
  }
}

async function prepareAsset(action) {
  const {id} = playingRecord;
  const status = byId("release-status");
  pendingAssets.set(id, action);
  updateButtons();
  setStatus(status, action === "thumbnail" ? "이 곡에 맞는 썸네일을 생성하고 있어요." : "선택한 버전을 공개용으로 묶고 있어요.");
  try {
    await api(songPath(id) + "/" + action, {});
    const updated = await api(songPath(id));
    if (playingRecord.id === id) {
      showPlayer(updated);
      setStatus(status, action === "thumbnail" ? "썸네일을 저장했어요." : "공개용 묶음이 준비됐어요.");
    }
  } catch (error) {
    if (playingRecord.id === id) setStatus(status, error.message, true);
  } finally {
    pendingAssets.delete(id);
    updateButtons();
  }
}

byId("copy-handoff").onclick = async () => {
  const {id, song, release_path} = playingRecord;
  const status = byId("release-status");
  const text = "〈" + song.title + "〉 이 버전으로 확정했어요.\n"
    + "곡 ID " + id + "\n공개용 ZIP " + release_path + "\n"
    + "음원, 악보, 가사, 설정, 썸네일과 모델 라이선스(release.json)를 확인한 뒤 공개하세요.";
  try {
    await navigator.clipboard.writeText(text);
    setStatus(status, "공개 메모를 복사했어요.");
  } catch {
    const field = byId("handoff-text");
    field.hidden = false;
    field.value = text;
    field.focus();
    field.select();
    setStatus(status, "선택된 문구를 복사해 주세요.");
  }
};

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (generating || !validSettings()) return;
  generating = true;
  updateButtons();
  setStatus(byId("generate-status"), "생성을 요청하고 있어요.");
  try {
    const song = readSong();
    const voiceReference = song.language === "Instrumental" ? "" : voiceReferenceId;
    const job = await api("/api/generate", {song, voice_reference: voiceReference});
    activeId = job.id;
    await refresh();
  } catch (error) {
    generating = false;
    setStatus(byId("generate-status"), error.message, true);
    updateButtons();
  }
});

form.addEventListener("input", (event) => {
  const {name, value} = event.target;
  if (manualNames.includes(name)) choices[name] = null;
  if (["bpm", "key", "language", "lyrics"].includes(name)) setScore("new");
  if (name === "abc") {
    if (scoreMode === "loaded") loadedAbc = value;
    else {
      manualAbc = value;
      scoreMode = "manual";
    }
  }
  syncForm();
  saveDraft();
  if (name === "lyrics" || name === "language") lyricsChanged();
});
fields.lyrics.addEventListener("compositionstart", () => { composing = true; });
fields.lyrics.addEventListener("compositionend", () => {
  composing = false;
  lyricsChanged();
});

for (const button of document.querySelectorAll("[data-manual]")) {
  button.onclick = () => {
    useChoice(button.dataset.manual, null);
    syncForm();
    saveDraft();
  };
}
for (const button of document.querySelectorAll("[data-score]")) {
  button.onclick = () => {
    setScore(button.dataset.score);
    syncForm();
    saveDraft();
  };
}
for (const button of document.querySelectorAll("[data-duration]")) {
  button.onclick = () => applySong({duration: button.dataset.duration});
}
for (const button of document.querySelectorAll("[data-suggest]")) {
  button.onclick = () => requestSuggestion(button.dataset.suggest);
}
for (const mode of sidebarDirections) {
  byId(mode + "-direction").addEventListener("input", saveDraft);
}
byId("use-listed").onclick = () => applySong({custom_instruments: ""});
byId("reset-settings").onclick = () => {
  RelayAudition.stop();
  applySong({...Object.fromEntries(manualNames.map((name) => [name, defaults[name]])),
    instruments: defaults.instruments, duration: defaults.duration, abc: ""});
  setStatus(byId("generate-status"), "템포·조성·악기·편곡·길이·악보 선택을 기본값으로 돌렸어요. 입력값은 보관했어요.");
};
byId("make-lyric-preview").onclick = () => lyricsChanged(true);
byId("voice-reference").onchange = (event) => {
  voiceReferenceId = event.target.value;
  showSelectedVoiceProfile();
  saveDraft();
};
byId("make-voice-audition").onclick = requestVoiceAudition;
byId("voice-audition-select").onchange = (event) => {
  selectedAuditionId = event.target.value;
  renderVoiceAuditions(voiceAuditions);
  updateButtons();
};
byId("voice-upload").onchange = updateButtons;
byId("save-voice-audition").onclick = () => saveVoice(false);
byId("import-voice-profile").onclick = () => saveVoice(true);
byId("voice-compare").onclick = () => {
  if (!playingRecord?.voice_applied) return;
  playingOriginal = !playingOriginal;
  const position = player.currentTime;
  player.src = songPath(playingRecord.id) + (playingOriginal ? "/original.wav" : "/song.wav");
  player.currentTime = position;
  showPlayer(playingRecord);
  player.play().catch(() => {});
};
byId("make-thumbnail").onclick = () => prepareAsset("thumbnail");
byId("confirm-release").onclick = () => prepareAsset("release");
for (const playing of audioPlayers) {
  playing.addEventListener("play", () => {
    RelayAudition.stop();
    for (const audio of audioPlayers) if (audio !== playing) audio.pause();
  });
}

async function init() {
  try {
    const options = await api("/api/options");
    defaults = options.default;
    catalog = options.instruments;
    setupEngines(options.engines);
    setupOptions();
    restoreDraft();
    syncForm();
    await refresh();
    setInterval(refresh, 2500);
  } catch (error) {
    setStatus(byId("generate-status"), error.message, true);
  }
}

init();
