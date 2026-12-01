'use strict';
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const text = fs.readFileSync('static/js/reading_intervals.js', 'utf8');
const readingMeter = vm.runInNewContext(text.split('const ReadingIntervals =')[0]+'\nreadingMeter');
const spans = [];
const observe = readingMeter((start, end) => spans.push([start,end]));
observe(true, 1000, 0);
observe(true, 6000, 5000);
observe(false, 6200, 5200);
observe(false, 30000, 29000);
observe(true, 31000, 30000);
observe(true, 32000, 31000);
observe(true, 92000, 31000); // wall clock advances during sleep, monotonic clock pauses
observe(false, 92500, 31500);
observe(true, 100000, 39000);
observe(true, 200000, 139000); // frozen event loop, both clocks advance
observe(true, 202000, 141000);
observe(true, 50000, 142000); // manual clock correction
observe(false, 50100, 142100);
assert.deepEqual(spans, [[1000,6000],[6000,6200],[31000,32000],[92000,92500],[200000,202000],[50000,50100]]);
console.log('reading intervals: focus, wall clock adjustment and both suspend clocks passed');
