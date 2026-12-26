import http from 'node:http';
import express from 'express';
import winston from 'winston';
import pino from 'pino';
import { setAttributes, captureError } from '@alertmend/node';
import body from './body.js';
body({ express, http, winston, pino, alertmend: { setAttributes, captureError } });
