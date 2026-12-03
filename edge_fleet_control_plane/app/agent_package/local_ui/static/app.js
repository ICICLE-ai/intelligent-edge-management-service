'use strict';
const byId = id => document.getElementById(id);
const navLinks = Array.from(document.querySelectorAll('.sidebar__nav a'));
let currentView;
let deployments = [];
let localCameras = [];
const localTiles = new Map();
let reading = false;
let logRequest = 0;
const pending = new Set();

function showView(focusHeading) {
  const link = navLinks.find(item => item.hash === location.hash) || navLinks[0];
  const view = link.hash.slice(1);
  if (currentView === view) return;
  if (currentView === 'cameras') localTiles.forEach(tile => tile.pause());
  currentView = view;
  navLinks.forEach(item => {
    const selected = item === link;
    item.classList.toggle('is-active', selected);
    if (selected) item.setAttribute('aria-current', 'page');
    else item.removeAttribute('aria-current');
    byId('view-' + item.hash.slice(1)).hidden = !selected;
  });
  const label = link.textContent.trim();
  byId('view-name').textContent = label;
  document.title = label + ' · Device console · IEMS';
  if (view === 'cameras') renderCameras(localCameras);
  if (view === 'logs') readLogs();
  if (focusHeading) {
    byId('view-' + view).querySelector('h1').focus();
    window.scrollTo(0, 0);
  }
}

function element(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function button(text, fn) {
  const node = element('button', text, 'btn btn--outline btn--sm');
  node.type = 'button';
  node.addEventListener('click', fn);
  return node;
}
function setStatus(node, label) {
  const value = label.toLowerCase();
  let tone = 'neutral';
  if (['active', 'available', 'connected', 'running'].includes(value)) tone = 'green';
  else if (['failed', 'dead', 'error', 'unavailable', 'offline'].includes(value)) tone = 'red';
  else if (['awaiting heartbeat', 'overdue', 'activating', 'starting', 'stopping', 'restarting', 'pulling', 'downloading', 'delivering', 'pending', 'unknown', 'degraded'].includes(value)) tone = 'yellow';
  else if (['inactive', 'stopped', 'exited'].includes(value)) tone = 'grey';
  node.textContent = label;
  node.className = 'badge badge--' + tone;
}
async function request(path, init) {
  const response = await fetch(path, init);
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || 'Request failed.');
  return data;
}
async function act(row, action) {
  if (pending.has(row.id) || !window.confirm(action + ' deployment “' + row.title + '” on this device?')) return;
  pending.add(row.id);
  renderRows();
  const notice = byId('notice');
  notice.hidden = false;
  notice.textContent = 'Submitting ' + action + '…';
  try {
    const result = await request('/api/deployments/' + encodeURIComponent(row.id) + '/' + action,
      {method: 'POST', headers: {'X-IEMS-Action': '1'}});
    notice.textContent = row.title + ' · ' + result.message;
  } catch (error) {
    notice.textContent = error.message;
  } finally {
    pending.delete(row.id);
    refresh();
    renderRows();
  }
}
function renderRows() {
  const tbody = byId('rows');
  tbody.textContent = '';
  for (const row of deployments) {
    const tr = element('tr');
    const app = element('td', row.title);
    app.appendChild(element('small', row.image || row.id));
    const runtime = element('td');
    setStatus(runtime.appendChild(element('span')), row.observed || 'Unknown');
    runtime.appendChild(element('small', row.name || 'No container recorded'));
    const desired = element('td');
    setStatus(desired.appendChild(element('span')), row.portal || 'Unknown');
    desired.appendChild(element('small', 'Desired: ' + (row.desired || 'unknown')));
    const controls = element('div', undefined, 'actions');
    if (row.logs) controls.appendChild(button('Logs', () => {
      byId('source').value = row.id;
      location.hash = 'logs';
    }));
    row.actions.forEach(action => {
      const control = button(action === 'stop' ? 'Stop' : 'Restart', () => act(row, action));
      control.disabled = pending.has(row.id);
      controls.appendChild(control);
    });
    const cell = element('td');
    cell.appendChild(controls);
    tr.append(app, runtime, desired, cell);
    tbody.appendChild(tr);
  }
  if (!deployments.length) {
    const cell = element('td', 'No IEMS deployments recorded on this device.', 'empty-row');
    cell.colSpan = 4;
    const tr = element('tr'); tr.appendChild(cell); tbody.appendChild(tr);
  }
  const source = byId('source');
  const previous = source.value;
  while (source.options.length > 1) source.remove(1);
  deployments.filter(row => row.logs).forEach(row => source.add(new Option(row.title, row.id)));
  source.value = previous;
  if (!source.value) {
    source.value = 'agent';
    if (currentView === 'logs') readLogs();
  }
}
function renderOverviewList(listId, shownId, entries) {
  const limit = 3;
  const list = byId(listId);
  list.textContent = '';
  for (const entry of entries.slice(0, limit)) {
    const item = element('li');
    item.appendChild(element('strong', entry.title));
    if (entry.detail) item.appendChild(element('small', entry.detail));
    list.appendChild(item);
  }
  byId(shownId).textContent = entries.length > limit ? limit + ' of ' + entries.length + ' shown' : '';
}
function renderOverview(data) {
  const running = data.deployments.filter(row => row.observed === 'running');
  byId('app-count').textContent = data.docker ? running.length : '—';
  renderOverviewList('running-apps', 'apps-shown', running.map(row => ({title: row.title, detail: row.name})));
  byId('apps-empty').hidden = running.length > 0;
  byId('apps-empty').textContent = data.docker ? 'No apps running on this device.' : 'Docker is unavailable.';

  byId('camera-count').textContent = localCameras.length;
  renderOverviewList('overview-cameras', 'cameras-shown', localCameras.map(camera => ({
    title: camera.label,
    detail: camera.processed_url ? 'Raw and processed frames' : 'Raw frames'
  })));
  byId('overview-cameras-empty').hidden = localCameras.length > 0;
  byId('overview-cameras-empty').textContent = 'Waiting for a local camera preview.';
}
function startLocalFrames(viewport, url, label) {
  const image = element('img');
  const message = element('p', 'Waiting for a fresh frame…');
  image.alt = label;
  image.hidden = true;
  viewport.append(image, message);
  let timer;
  function load() {
    if (document.hidden) timer = setTimeout(load, 1000);
    else image.src = url + '?t=' + Date.now();
  }
  function received(ok) {
    image.hidden = !ok;
    message.hidden = ok;
    timer = setTimeout(load, ok ? 250 : 1000);
  }
  image.onload = () => received(true);
  image.onerror = () => received(false);
  load();
  return () => {
    clearTimeout(timer);
    image.onload = image.onerror = null;
  };
}
function createCameraTile(url, label, processedUrl) {
  const node = element('div', undefined, 'card camera-tile');
  const head = element('div', undefined, 'camera-head');
  const title = element('h4', label);
  const viewport = element('div', undefined, 'camera-viewport');
  const toggle = button('Hide', () => viewport.hidden ? open() : close());
  head.appendChild(title);
  let frameUrl = url;
  if (processedUrl) {
    const mode = element('select', undefined, 'select');
    mode.setAttribute('aria-label', label + ' frame type');
    mode.add(new Option('Raw', url));
    mode.add(new Option('Processed', processedUrl));
    mode.addEventListener('change', () => {
      frameUrl = mode.value;
      pause();
      resume();
    });
    head.appendChild(mode);
  }
  head.appendChild(toggle);
  node.append(head, viewport);
  let stopFrames;
  function pause() {
    if (stopFrames) stopFrames();
    stopFrames = null;
    viewport.textContent = '';
  }
  function resume() {
    if (!viewport.hidden && !stopFrames) {
      stopFrames = startLocalFrames(viewport, frameUrl, title.textContent);
    }
  }
  function open() {
    viewport.hidden = false;
    toggle.textContent = 'Hide';
    toggle.setAttribute('aria-expanded', 'true');
    resume();
  }
  function close() {
    pause();
    viewport.hidden = true;
    toggle.textContent = 'Show';
    toggle.setAttribute('aria-expanded', 'false');
  }
  open();
  return {node, title, close, pause, resume, processedUrl};
}
function renderCameras(localCameras) {
  const grid = byId('local-cameras');
  const cameras = new Map(localCameras.map(camera => [camera.url, camera]));
  for (const [url, tile] of localTiles) {
    if (!cameras.has(url)) {
      tile.close();
      tile.node.remove();
      localTiles.delete(url);
    }
  }
  // Keep existing previews attached when a camera reconnects.
  let next = null;
  for (const [url, camera] of Array.from(cameras).reverse()) {
    const label = camera.label;
    let tile = localTiles.get(url);
    if (tile && tile.processedUrl !== camera.processed_url) {
      tile.close();
      tile.node.remove();
      tile = null;
    }
    if (!tile) {
      tile = createCameraTile(url, label, camera.processed_url);
      grid.insertBefore(tile.node, next);
      localTiles.set(url, tile);
    } else if (tile.title.textContent !== label) {
      tile.title.textContent = label;
    }
    tile.resume();
    next = tile.node;
  }
  grid.dataset.count = String(cameras.size);
  grid.parentElement.hidden = cameras.size === 0;
  byId('camera-empty').hidden = cameras.size > 0;
}
async function readLogs() {
  const token = ++logRequest;
  const source = byId('source').value;
  byId('output').textContent = 'Reading logs…';
  let text;
  try {
    const result = await request('/api/logs?source=' + encodeURIComponent(source));
    text = result.message || 'No log entries.';
  } catch (error) { text = error.message; }
  if (token === logRequest) byId('output').textContent = text;
}
async function refresh() {
  if (reading) return;
  reading = true;
  byId('refresh').disabled = true;
  try {
    const data = await request('/api/status');
    byId('device').textContent = data.device;
    byId('identity').textContent = data.device_id
      ? [data.hostname !== data.device && data.hostname, data.device_id].filter(Boolean).join(' · ')
      : 'Awaiting device enrollment';
    const agentLabel = data.agent === 'unavailable' ? 'Status unavailable' : data.agent.charAt(0).toUpperCase() + data.agent.slice(1);
    setStatus(byId('agent'), agentLabel);
    byId('version').textContent = data.version || '';
    setStatus(byId('docker'), data.docker ? 'Available' : 'Unavailable');
    const awaiting = data.device_id ? 'Awaiting heartbeat' : 'No heartbeat yet';
    setStatus(byId('portal'), data.recent ? 'Connected' : data.heartbeat ? 'Overdue' : awaiting);
    byId('beat').textContent = data.heartbeat ? 'Last success ' + new Date(data.heartbeat * 1000).toLocaleTimeString() : '';
    const p = data.platform;
    byId('platform').textContent = [p.jetson_model || p.machine, p.l4t_version && 'L4T ' + p.l4t_version,
      p.tensorrt_version && 'TensorRT ' + p.tensorrt_version].filter(Boolean).join('  ·  ');
    if (!byId('rows').firstChild || JSON.stringify(deployments) !== JSON.stringify(data.deployments)) {
      deployments = data.deployments;
      renderRows();
    }
    localCameras = data.local_cameras || [];
    renderOverview(data);
    if (currentView === 'cameras') renderCameras(localCameras);
    byId('updated').textContent = 'Updated ' + new Date().toLocaleTimeString();
  } catch (error) { byId('updated').textContent = 'Could not refresh: ' + error.message; }
  finally { reading = false; byId('refresh').disabled = false; }
}
byId('refresh').addEventListener('click', refresh);
byId('read').addEventListener('click', readLogs);
byId('source').addEventListener('change', readLogs);
window.addEventListener('hashchange', () => showView(true));
showView(false);
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 10000);
