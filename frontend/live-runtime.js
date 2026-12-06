(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.PlantPulseLiveRuntime = factory();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  class AudioPlaybackController {
    constructor(context, {onEnded} = {}) {
      this.context = context;
      this.onEnded = onEnded;
      this.sources = new Set();
      this.nextPlaybackTime = 0;
      this.generation = 0;
    }

    enqueue(buffer) {
      if (!this.context) return null;
      const generation = this.generation;
      const source = this.context.createBufferSource();
      source.buffer = buffer;
      source.connect(this.context.destination);
      const start = Math.max(this.context.currentTime, this.nextPlaybackTime);
      const item = {source, generation};
      this.sources.add(item);
      this.nextPlaybackTime = start + (Number(buffer.duration) || 0);
      source.onended = () => {
        if (!this.sources.delete(item)) return;
        if (item.generation === this.generation && this.onEnded) this.onEnded();
      };
      try {
        source.start(start);
      } catch (error) {
        this.sources.delete(item);
        try { source.disconnect(); } catch (_) {}
        throw error;
      }
      return item;
    }

    cancel() {
      this.generation += 1;
      const items = [...this.sources];
      this.sources.clear();
      this.nextPlaybackTime = this.context ? this.context.currentTime : 0;
      items.forEach(({source}) => {
        source.onended = null;
        try { source.stop(0); } catch (_) {}
        try { source.disconnect(); } catch (_) {}
      });
      return items.length;
    }

    activeCount() {
      return this.sources.size;
    }
  }

  class TurnLatencyTracker {
    constructor() {
      this.turns = new Map();
    }

    speechEnded(turnId, timestamp) {
      if (!turnId || !Number.isFinite(timestamp)) return;
      this.turns.set(turnId, {
        speechEndedAt: timestamp,
        firstAudioAt: null,
        interrupted: false,
      });
    }

    firstAudio(turnId, timestamp) {
      const turn = this.turns.get(turnId);
      if (!turn || turn.interrupted || !Number.isFinite(timestamp)) return false;
      if (timestamp < turn.speechEndedAt || turn.firstAudioAt !== null) return false;
      turn.firstAudioAt = timestamp;
      return true;
    }

    interrupt(turnId) {
      const turn = this.turns.get(turnId);
      if (turn) turn.interrupted = true;
    }

    duration(turnId) {
      const turn = this.turns.get(turnId);
      if (!turn || turn.firstAudioAt === null) return null;
      const duration = turn.firstAudioAt - turn.speechEndedAt;
      return Number.isFinite(duration) && duration >= 0 ? duration : null;
    }
  }

  function resultKey(result) {
    if (result?.document_id) {
      return `${result.document_id}|${result.version || ''}`.trim().toUpperCase();
    }
    return String(result?.source_reference || `${result?.title || ''}|${result?.version || ''}`).trim().toUpperCase();
  }

  function dedupeKnowledgeResults(retrievals) {
    const seen = new Set();
    const results = [];
    for (const retrieval of retrievals || []) {
      for (const result of retrieval?.results || []) {
        const key = resultKey(result);
        if (!key || seen.has(key)) continue;
        seen.add(key);
        results.push(result);
      }
    }
    return results;
  }

  function isExplicitConfirmationCandidate(value) {
    const text = String(value || '')
      .normalize('NFKC')
      .toLowerCase()
      .replace(/[^a-z0-9\u0900-\u097f']+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim();
    if (!text) return false;
    const affirmative = '(?:yes|yeah|yep|haan|ha|हाँ|हां)';
    const action = '(?:confirm|confirmed|confirm karo|confirm kar do|create|create karo|bana|banao|bana do|execute|execute karo)';
    return new RegExp(`^(?:${affirmative}|${action})$`, 'i').test(text)
      || new RegExp(`^${affirmative} ${action}$`, 'i').test(text)
      || new RegExp(`^${action} (?:please|karo|kar do)?$`, 'i').test(text);
  }

  function shouldAcceptReadback(current, pendingActionId, readbackText) {
    if (!pendingActionId || !String(readbackText || '').trim()) return false;
    return !(
      current?.pending_action_id === pendingActionId
      && current?.state === 'READBACK_IN_PROGRESS'
      && current?.pendingReadbackText === readbackText
    );
  }

  function canQueueAudio(turnId, socketOpen) {
    return Boolean(turnId) && socketOpen === true;
  }

  return {
    AudioPlaybackController,
    TurnLatencyTracker,
    dedupeKnowledgeResults,
    isExplicitConfirmationCandidate,
    shouldAcceptReadback,
    canQueueAudio,
  };
});
