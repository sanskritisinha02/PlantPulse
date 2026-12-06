(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.PlantPulseTranscriptStore = factory();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  function normalize(value) {
    return String(value || '')
      .normalize('NFKC')
      .toLowerCase()
      .replace(/[^\p{L}\p{N}\s']+/gu, ' ')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function collapseRepeatedText(value) {
    const text = String(value || '').trim();
    if (!text) return '';
    const words = text.split(/\s+/);
    for (let size = Math.floor(words.length / 2); size >= 2; size -= 1) {
      const left = normalize(words.slice(0, size).join(' '));
      const right = normalize(words.slice(size, size * 2).join(' '));
      if (left && left === right) {
        const suffix = words.slice(size * 2).join(' ');
        return `${words.slice(0, size).join(' ')}${suffix ? ` ${suffix}` : ''}`.trim();
      }
    }
    return text;
  }

  function mergeText(current, incoming) {
    if (!current) return incoming;
    if (!incoming || normalize(current) === normalize(incoming)) return current;
    const currentNorm = normalize(current);
    const incomingNorm = normalize(incoming);
    if (incomingNorm.startsWith(currentNorm)) return incoming;
    if (currentNorm.startsWith(incomingNorm)) return current;
    if (incomingNorm.includes(currentNorm)) return incoming;
    if (currentNorm.includes(incomingNorm)) return current;

    // Some streaming providers emit overlapping fragments. Keep the longest
    // suffix/prefix overlap and append only the new words.
    const currentWords = current.split(/\s+/);
    const incomingWords = incoming.split(/\s+/);
    const maxOverlap = Math.min(currentWords.length, incomingWords.length);
    for (let size = maxOverlap; size > 0; size -= 1) {
      const left = currentWords.slice(-size).map(normalize).join(' ');
      const right = incomingWords.slice(0, size).map(normalize).join(' ');
      if (left === right) {
        return `${current} ${incomingWords.slice(size).join(' ')}`.replace(/\s+/g, ' ').trim();
      }
    }
    return `${current} ${incoming}`.replace(/\s+/g, ' ').trim();
  }

  class TranscriptStore {
    constructor() {
      this.messages = [];
      this.turnCounter = 0;
      this.finalKeys = new Set();
      this.finalizedTurns = new Set();
    }

    beginUserTurn() {
      this.turnCounter += 1;
      return `turn-${this.turnCounter}`;
    }

    upsert(speaker, text, finished, turnId) {
      const clean = collapseRepeatedText(text);
      if (!clean) return false;
      const turn = turnId || 'turn-unknown';
      const normalized = normalize(clean);
      const finalKey = `${speaker}|${turn}|${normalized}`;
      const turnKey = `${speaker}|${turn}`;
      if (finished && (this.finalKeys.has(finalKey) || this.finalizedTurns.has(turnKey))) return false;
      if (!finished && this.finalizedTurns.has(turnKey)) return false;

      let index = this.messages.findIndex(
        (message) => message.speaker === speaker && message.turnId === turn,
      );
      if (index < 0) {
        this.messages.push({ speaker, turnId: turn, text: clean, partial: !finished });
      } else {
        const message = this.messages[index];
        message.text = finished && message.partial ? clean : mergeText(message.text, clean);
        message.partial = !finished;
      }
      if (finished) {
        this.finalKeys.add(finalKey);
        this.finalizedTurns.add(turnKey);
      }
      return true;
    }

    interrupt(speaker, turnId) {
      const before = this.messages.length;
      this.messages = this.messages.filter(
        (message) => !(message.speaker === speaker && message.turnId === turnId && message.partial),
      );
      return this.messages.length !== before;
    }
  }

  return TranscriptStore;
});
