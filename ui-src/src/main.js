import './styles.css';
import { on, send } from './bridge.js';

on('app:info', ({ version, engine }) => {
  document.getElementById('version').textContent = `v${version}`;
  document.getElementById('engine-status').textContent = engine;
});

send('app:ready');
