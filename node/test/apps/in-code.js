const alertmend = require('@alertmend/node');
const http = require('http'); const express = require('express'); const winston = require('winston'); const pino = require('pino');
require('./body.js')({ express, http, alertmend, winston, pino });
