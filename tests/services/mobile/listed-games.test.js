'use strict';

// A Wii's replays have no connect codes. The phone used to list only games
// under your codes, so every one of them was synced and then hidden.

const assert = require('node:assert/strict');
const path = require('node:path');
const test = require('node:test');
const { pathToFileURL } = require('node:url');

let listedGames, shownGames;
test.before(async () => {
  ({ listedGames, shownGames } = await import(pathToFileURL(path.join(
    __dirname, '..', '..', '..', 'services', 'mobile', 'src', 'listed-games.js')).href));
});

const player = (port, code = null, character = 2) => ({ port, code, character, type: 0 });
const game = (id, players, more = {}) => ({
  id, players, stage: 31, user_port: null, start_at: '2026-01-09T20:15:00+00:00', ...more,
});
const ids = (games, claimed = true) => listedGames(games, claimed).map((g) => g.id);

test('offline games are listed beside yours, dated or not', () => {
  assert.deepEqual(ids([
    game('yours', [player(1, 'ME#1'), player(2, 'YOU#2')], { user_port: 1 }),
    game('wii', [player(2), player(4)]),
    game('wii-undated', [player(2, ''), player(4, '')], { start_at: null }),
    game('wii-marked', [player(2), player(4)], { user_port: 4 }),
  ]), ['yours', 'wii', 'wii-undated', 'wii-marked']);
});

test('other people\'s online games stay hidden once you claimed a code', () => {
  const games = [
    game('theirs', [player(1, 'A#1'), player(2, 'B#2')]),
    game('half-known', [player(1), player(2, 'B#2')]),
  ];
  assert.deepEqual(ids(games), []);
  assert.deepEqual(ids(games, false), ['theirs', 'half-known']);
});

test('games the player cannot draw are never listed', () => {
  assert.deepEqual(ids([
    game('solo', [player(1)]), game('empty', []), game('no-players', undefined),
    game('modded-character', [player(1), player(2, null, 26)]),
    game('modded-stage', [player(1), player(2)], { stage: 326 }),
  ], false), []);
});

test('CPU and practice games are shown and counted only with the switch on', (t) => {
  const saved = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  t.after(() => saved ? Object.defineProperty(globalThis, 'localStorage', saved) : delete globalThis.localStorage);
  let stored = null;
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: () => stored } });
  const cpu = (port) => ({ ...player(port), type: 1 });
  const library = listedGames([
    game('yours', [player(1, 'ME#1'), player(2, 'YOU#2')], { user_port: 1 }),
    game('wii', [player(2), player(4)]),
    game('wii-marked', [player(2), player(4)], { user_port: 4 }),
    game('cpu', [player(1), cpu(2)]),
    game('cpu-marked', [player(1), cpu(2)], { user_port: 1 }),
    game('cpu-only', [cpu(1), cpu(2)]),
    game('two-and-cpu', [player(1), player(2), cpu(3)]),
  ], true);
  assert.equal(library.length, 7);
  const shown = () => shownGames(library).map((g) => g.id);
  assert.deepEqual(shown(), ['yours', 'wii', 'wii-marked']);
  stored = '1';
  assert.deepEqual(shown(), library.map((g) => g.id));
});
