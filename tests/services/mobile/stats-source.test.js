'use strict';

// The phone's Stats tab over offline games (a Wii: no connect codes) the player
// marked themselves in, by the desktop's rule.

const assert = require('node:assert/strict');
const path = require('node:path');
const test = require('node:test');
const { pathToFileURL } = require('node:url');

let compute, unmarkedSingles;
test.before(async () => {
  ({ compute, unmarkedSingles } = await import(pathToFileURL(path.join(
    __dirname, '..', '..', '..', 'services', 'mobile', 'src', 'stats.js')).href));
});

const seat = (port, character, code = null, type = 0) => ({ port, character, code, type });
const game = (players, more = {}) => ({
  players, stage: 31, start_at: '2026-01-09T20:15:00', duration_s: 60, user_port: null, result: null, ...more,
});
const GAMES = [
  game([seat(1, 2, 'ME#1'), seat(2, 9, 'YOU#2')], { user_port: 1, result: 'win' }),
  game([seat(1, 20), seat(2, 9)], { user_port: 1, result: 'win' }),
  game([seat(1, 9), seat(2, 20)], { user_port: 2, result: 'loss' }),
  game([seat(1, 20), seat(2, 9)]),
  game([seat(1, 20), seat(2, 9, null, 1)], { user_port: 1, result: 'win' }),            // a CPU
  game([seat(1, 20), seat(2, 9), seat(3, 2), seat(4, 2)], { user_port: 1, is_teams: true }),
];
const record = (source, more = {}) => {
  const o = compute(GAMES, { myChar: '', start: '', end: '', source, ...more }).overview;
  return [o.games, o.wins, o.losses];
};

test('Online is what it always was; Offline and All add the marked games', () => {
  assert.deepEqual(record(undefined), [1, 1, 0]);
  assert.deepEqual(record('online'), [1, 1, 0]);
  assert.deepEqual(record('offline'), [2, 1, 1]);
  assert.deepEqual(record('all'), [3, 2, 1]);
  assert.deepEqual(record('all', { myChar: '20' }), [2, 1, 1]);
});

test('games waiting for a mark are counted apart, without CPU games or doubles', () => {
  assert.equal(unmarkedSingles(GAMES), 1);
});
