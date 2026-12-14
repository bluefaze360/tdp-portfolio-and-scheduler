// Owner dashboard: lists appointments and confirms, cancels, or deletes them,
// and lists contact-form leads. Both come from public forms, so everything is
// rendered with textContent (never innerHTML).

const app = document.getElementById('admin-app');
const list = document.getElementById('admin-list');
const message = document.getElementById('admin-message');
const csrfToken = document.querySelector('meta[name="csrf-token"]').content;
const timeZone = app.dataset.timezone;
const mapsKey = app.dataset.mapsKey;
const FILTERS = ['pending', 'confirmed', 'cancelled', 'all', 'leads'];

let appointments = [];
let leads = [];
let filter = FILTERS.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'pending';

const whenFormat = new Intl.DateTimeFormat('en-US', {
  timeZone, weekday: 'short', month: 'short', day: 'numeric', year: 'numeric',
  hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
});
const shortFormat = new Intl.DateTimeFormat('en-US', {
  timeZone, month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
});

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function showMessage(text, kind = 'info') {
  message.textContent = text;
  message.dataset.kind = kind;
  message.hidden = false;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken, ...(options.headers || {}) },
  });
  if (response.status === 401) {
    // Session expired or signed out elsewhere.
    location.href = '/admin/login';
    throw new Error('Signed out');
  }
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (body.error) detail = body.error;
    } catch (_) { /* no JSON body */ }
    throw new Error(detail);
  }
  return response.status === 204 ? null : response.json();
}

async function load() {
  try {
    [appointments, leads] = await Promise.all([api('/api/appointments'), api('/api/leads')]);
    render();
  } catch (error) {
    if (error.message !== 'Signed out') {
      list.replaceChildren(el('p', 'admin-alert', `Couldn't load the dashboard: ${error.message}`));
    }
  }
}

function detailRow(label, value, href) {
  if (!value) return null;
  const row = el('div', 'admin-detail');
  row.append(el('dt', null, label));
  const dd = el('dd');
  if (href) {
    const link = el('a', null, value);
    link.href = href;
    if (href.startsWith('https://')) {
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
    }
    dd.append(link);
  } else {
    dd.textContent = value;
  }
  row.append(dd);
  return row;
}

function actionButton(label, className, handler) {
  const button = el('button', `admin-button ${className}`, label);
  button.type = 'button';
  button.addEventListener('click', handler);
  return button;
}

// Link that opens the job site in Google Maps (no key needed).
function mapsLink(appt) {
  const query = appt.latitude !== null ? `${appt.latitude},${appt.longitude}` : appt.address;
  return query ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}` : null;
}

// Embedded map with a pin at the geocoded job site (Maps Embed API, free).
function renderMap(appt) {
  if (!mapsKey || appt.latitude === null || appt.longitude === null) return null;
  const params = new URLSearchParams({ key: mapsKey, q: `${appt.latitude},${appt.longitude}`, zoom: '15' });
  const frame = el('iframe', 'admin-map');
  frame.src = `https://www.google.com/maps/embed/v1/place?${params}`;
  frame.title = `Map of ${appt.address || 'the job site'}`;
  frame.loading = 'lazy';
  // The page sends no referrer cross-site; the map needs one so a key
  // restricted to this site's address is accepted.
  frame.referrerPolicy = 'strict-origin-when-cross-origin';
  frame.allowFullscreen = true;
  return frame;
}

// Compare addresses ignoring case, punctuation, spacing, and a trailing country.
function sameAddress(a, b) {
  const norm = (text) => (text || '').toLowerCase().replace(/,?\s*usa$/, '').replace(/[^a-z0-9]/g, '');
  return norm(a) === norm(b);
}

// Notes under the address: Google's version of it, and how much to trust the pin.
function addressCheckRow(appt) {
  if (!appt.address) return null;
  const notes = [];
  if (appt.latitude === null) {
    if (mapsKey) notes.push(el('span', 'admin-flag', 'Not found on the map. Check the address'));
  } else {
    if (appt.geocode_approximate) {
      notes.push(el('span', 'admin-flag', 'Approximate location. Check the address'));
    }
    if (appt.geocoded_address && !sameAddress(appt.address, appt.geocoded_address)) {
      notes.push(el('span', 'admin-geocoded', `Google: ${appt.geocoded_address}`));
    }
  }
  if (notes.length === 0) return null;
  const row = el('div', 'admin-detail');
  row.append(el('dt', null, ''));
  const dd = el('dd', 'admin-address-check');
  dd.append(...notes);
  row.append(dd);
  return row;
}

function renderCard(appt) {
  const start = new Date(appt.requested_start);
  const card = el('article', `admin-card status-${appt.status}`);
  if (start < new Date()) card.classList.add('is-past');

  const head = el('header', 'admin-card-head');
  head.append(el('h2', null, whenFormat.format(start)));
  head.append(el('span', `admin-status admin-status-${appt.status}`, appt.status));
  card.append(head);

  const title = el('p', 'admin-card-title');
  title.append(el('strong', null, appt.client_name), document.createTextNode(` · ${appt.project_type}`));
  card.append(title);

  const details = el('dl', 'admin-details');
  [
    detailRow('Email', appt.client_email, `mailto:${appt.client_email}`),
    detailRow('Phone', appt.client_phone, appt.client_phone ? `tel:${appt.client_phone}` : null),
    detailRow('Address', appt.address, appt.address ? mapsLink(appt) : null),
    addressCheckRow(appt),
    detailRow('Notes', appt.notes),
    detailRow('Booked', appt.created_at ? shortFormat.format(new Date(appt.created_at)) : null),
    detailRow('ID', `#${appt.id}`),
  ].forEach((row) => row && details.append(row));
  const map = renderMap(appt);
  if (map) {
    const body = el('div', 'admin-card-body has-map');
    body.append(details, map);
    card.append(body);
  } else {
    card.append(details);
  }

  const actions = el('div', 'admin-actions');
  const who = `${appt.client_name}'s appointment on ${shortFormat.format(start)}`;
  if (appt.status === 'pending') {
    actions.append(actionButton('Confirm', 'admin-button-primary', () =>
      changeStatus(appt, 'confirmed', `Confirm ${who}?\n\nThey'll get a confirmation email.`)));
  }
  if (appt.status === 'pending' || appt.status === 'confirmed') {
    actions.append(actionButton('Cancel', 'admin-button-warning', () =>
      changeStatus(appt, 'cancelled', `Cancel ${who}?\n\nThey'll get a cancellation email.`)));
  }
  actions.append(actionButton('Delete', 'admin-button-danger', () => remove(appt, who)));
  card.append(actions);
  return card;
}

function renderLeadCard(lead) {
  const card = el('article', 'admin-card lead-card');

  const head = el('header', 'admin-card-head');
  head.append(el('h2', null, lead.name));
  if (lead.created_at) head.append(el('span', 'admin-muted', whenFormat.format(new Date(lead.created_at))));
  card.append(head);

  card.append(el('p', 'admin-card-title', lead.project_type));
  card.append(el('p', 'admin-lead-message', lead.message));

  const details = el('dl', 'admin-details');
  [
    detailRow('Email', lead.email, `mailto:${lead.email}`),
    detailRow('Phone', lead.phone, lead.phone ? `tel:${lead.phone}` : null),
    detailRow('ID', `#${lead.id}`),
  ].forEach((row) => row && details.append(row));
  card.append(details);
  return card;
}

function render() {
  const counts = { all: appointments.length, pending: 0, confirmed: 0, cancelled: 0, leads: leads.length };
  appointments.forEach((a) => { counts[a.status] += 1; });

  document.querySelectorAll('.admin-tabs button').forEach((tab) => {
    const selected = tab.dataset.filter === filter;
    tab.setAttribute('aria-selected', String(selected));
    tab.querySelector('.admin-count').textContent = counts[tab.dataset.filter];
  });

  if (filter === 'leads') {
    // Newest first, as the API returns them.
    list.replaceChildren(...(leads.length ? leads.map(renderLeadCard) : [el('p', 'admin-muted', 'No leads yet.')]));
    return;
  }

  const shown = appointments
    .filter((a) => filter === 'all' || a.status === filter)
    .sort((a, b) => new Date(a.requested_start) - new Date(b.requested_start));

  if (shown.length === 0) {
    list.replaceChildren(el('p', 'admin-muted', filter === 'all'
      ? 'No appointments yet.'
      : `No ${filter} appointments.`));
    return;
  }
  list.replaceChildren(...shown.map(renderCard));
}

async function withButtonsDisabled(task) {
  const buttons = list.querySelectorAll('button');
  buttons.forEach((b) => { b.disabled = true; });
  try {
    await task();
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
  }
}

async function changeStatus(appt, status, prompt) {
  if (!window.confirm(prompt)) return;
  await withButtonsDisabled(async () => {
    try {
      await api(`/api/appointments/${appt.id}`, { method: 'PATCH', body: JSON.stringify({ status }) });
      showMessage(`${appt.client_name}'s appointment is now ${status}.`, 'success');
    } catch (error) {
      showMessage(error.message, 'error');
    }
  });
  await load();
}

async function remove(appt, who) {
  if (!window.confirm(`Permanently delete ${who}?\n\nNo email is sent. This can't be undone.`)) return;
  await withButtonsDisabled(async () => {
    try {
      await api(`/api/appointments/${appt.id}`, { method: 'DELETE' });
      showMessage(`Deleted ${appt.client_name}'s appointment.`, 'success');
    } catch (error) {
      showMessage(error.message, 'error');
    }
  });
  await load();
}

document.querySelectorAll('.admin-tabs button').forEach((tab) => {
  tab.addEventListener('click', () => {
    filter = tab.dataset.filter;
    history.replaceState(null, '', `#${filter}`);
    render();
  });
});
document.getElementById('admin-refresh').addEventListener('click', () => {
  message.hidden = true;
  load();
});

load();
