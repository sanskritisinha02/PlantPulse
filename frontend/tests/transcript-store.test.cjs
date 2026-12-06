const assert = require('node:assert/strict');
const TranscriptStore = require('../transcript-store.js');

const store = new TranscriptStore();
const turn = store.beginUserTurn();

assert.equal(store.upsert('You', 'Line 3 compressor', false, turn), true);
assert.equal(store.upsert('You', 'Line 3 compressor mein pressure drop', false, turn), true);
assert.equal(store.upsert('You', 'Line 3 compressor mein pressure drop ho raha hai', true, turn), true);
assert.equal(store.upsert('You', 'Line 3 compressor mein pressure drop ho raha hai', true, turn), false);
assert.equal(store.messages.length, 1);
assert.equal(store.messages[0].text, 'Line 3 compressor mein pressure drop ho raha hai');
assert.equal(store.messages[0].partial, false);

assert.equal(store.upsert('PlantPulse', 'I found the compressor', false, turn), true);
assert.equal(store.upsert('PlantPulse', 'I found the compressor SOP.', true, turn), true);
assert.equal(store.upsert('PlantPulse', 'I found the compressor SOP.', true, turn), false);
assert.equal(store.messages.length, 2);
assert.equal(store.messages[1].text, 'I found the compressor SOP.');

const duplicateResponseTurn = store.beginUserTurn();
const duplicateResponse = 'According to the synthetic documents, request a qualified inspection. Is there anything else?';
const duplicatedResponse = `${duplicateResponse} ${duplicateResponse}`;
assert.equal(store.upsert('PlantPulse', duplicatedResponse, true, duplicateResponseTurn), true);
assert.equal(store.messages.at(-1).text, duplicateResponse);

const finalReplacementTurn = store.beginUserTurn();
store.upsert('PlantPulse', 'The partial response was interrupted', false, finalReplacementTurn);
assert.equal(store.upsert('PlantPulse', 'The complete replacement response.', true, finalReplacementTurn), true);
assert.equal(store.messages.at(-1).text, 'The complete replacement response.');
assert.equal(
  store.upsert('PlantPulse', 'The complete replacement response!', true, finalReplacementTurn),
  false,
);
assert.equal(store.upsert('PlantPulse', 'stale trailing fragment', false, finalReplacementTurn), false);

const interruptedTurn = store.beginUserTurn();
store.upsert('You', 'Ruko', true, interruptedTurn);
store.upsert('PlantPulse', 'The previous answer was', false, interruptedTurn);
assert.equal(store.interrupt('PlantPulse', interruptedTurn), true);
assert.equal(store.messages.some((message) => message.turnId === interruptedTurn && message.speaker === 'PlantPulse'), false);

console.log('transcript store regression tests passed');
