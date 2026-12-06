const assert = require('node:assert/strict');
const {
  AudioPlaybackController,
  TurnLatencyTracker,
  dedupeKnowledgeResults,
  isExplicitConfirmationCandidate,
  shouldAcceptReadback,
  canQueueAudio,
} = require('../live-runtime.js');

class FakeSource {
  constructor() {
    this.stopCount = 0;
    this.disconnectCount = 0;
    this.onended = null;
  }

  connect() {}

  start(when) {
    this.startAt = when;
  }

  stop() {
    this.stopCount += 1;
  }

  disconnect() {
    this.disconnectCount += 1;
  }
}

class FakeContext {
  constructor() {
    this.currentTime = 10;
    this.sources = [];
    this.destination = {};
  }

  createBufferSource() {
    const source = new FakeSource();
    this.sources.push(source);
    return source;
  }
}

const context = new FakeContext();
const playback = new AudioPlaybackController(context);
playback.enqueue({duration: 1});
playback.enqueue({duration: 1});
assert.equal(playback.activeCount(), 2);
assert.equal(playback.cancel(), 2);
assert.equal(playback.activeCount(), 0);
assert.deepEqual(context.sources.map((source) => source.stopCount), [1, 1]);
assert.deepEqual(context.sources.map((source) => source.disconnectCount), [1, 1]);

const latency = new TurnLatencyTracker();
latency.speechEnded('turn-1', 1000);
latency.firstAudio('turn-1', 1583);
latency.speechEnded('turn-2', 2000);
assert.equal(latency.duration('turn-1'), 583);
assert.equal(latency.duration('turn-2'), null);
latency.firstAudio('turn-2', 1900);
assert.equal(latency.duration('turn-2'), null);
latency.interrupt('turn-1');
assert.equal(latency.duration('turn-1'), 583);

const retrievals = [
  {retrieval_id: 'r-2', results: [{document_id: 'SOP-COMP-001', version: 'v2'}, {document_id: 'MAN-COMP-003', version: 'v1'}]},
  {retrieval_id: 'r-1', results: [{document_id: 'SOP-COMP-001', version: 'v2'}, {document_id: 'HIST-2026-014', version: 'v1'}]},
];
assert.deepEqual(
  dedupeKnowledgeResults(retrievals).map((result) => result.document_id),
  ['SOP-COMP-001', 'MAN-COMP-003', 'HIST-2026-014'],
);

assert.equal(isExplicitConfirmationCandidate('Yeah, confirm'), true);
assert.equal(isExplicitConfirmationCandidate('Okay'), false);
assert.equal(isExplicitConfirmationCandidate('Beke dhang se paani dalo'), false);
assert.equal(isExplicitConfirmationCandidate('Please confirm the water cleaning'), false);

const activeReadback = {
  pending_action_id: 'pending-1',
  pendingReadbackText: 'COMP-L3-01 pressure drop inspection',
  state: 'READBACK_IN_PROGRESS',
};
assert.equal(shouldAcceptReadback(activeReadback, 'pending-1', activeReadback.pendingReadbackText), false);
assert.equal(shouldAcceptReadback({...activeReadback, state: 'PROPOSED'}, 'pending-1', activeReadback.pendingReadbackText), true);
assert.equal(canQueueAudio('turn-1', true), true);
assert.equal(canQueueAudio(null, true), false);
assert.equal(canQueueAudio('turn-1', false), false);

console.log('live runtime regression tests passed');
