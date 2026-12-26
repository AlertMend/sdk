'use strict';
// Lets the test apps load this checkout by its package name, as a customer's app would.
const fs = require('fs');
const path = require('path');
const dir = path.join(__dirname, '..', 'node_modules', '@alertmend');
fs.mkdirSync(dir, { recursive: true });
fs.rmSync(path.join(dir, 'node'), { recursive: true, force: true });
fs.symlinkSync(path.join(__dirname, '..'), path.join(dir, 'node'), 'junction');
