const $ = id => document.getElementById(id);
const form = $('settings'), fields = form.elements;
let initialized = false;
function sourceUI() {
  const local = fields.source.value === 'local';
  fields.moisture_min.disabled = fields.moisture_max.disabled = local;
  $('source-hint').textContent = local ? 'Physical knobs control the active range. Website values are retained.' : 'Website settings control the moisture range.';
}
fields.source.addEventListener('change', sourceUI);
function render(d, sync = false) {
  $('mode').textContent = d.simulated ? 'SIMULATED' : 'RASPBERRY PI';
  $('fault').hidden = !(d.error || d.display_error);
  $('fault').textContent = d.error ? 'Sensor fault: ' + d.error : d.display_error ? 'OLED fault: ' + d.display_error : '';
  const r = d.reading, s = d.effective;
  $('temp').textContent = r && !d.error ? `${r.temp_c.toFixed(1)} °C` : '--';
  $('moisture').textContent = r && !d.error ? `${r.moisture.toFixed(1)}%` : '--';
  $('fill').style.width = r && !d.error ? `${r.moisture}%` : '0%';
  $('temp-status').textContent = d.temp_status;
  $('moisture-status').textContent = d.moisture_status;
  $('pump').textContent = d.pump_on ? 'ON' : 'OFF';
  $('watering').textContent = d.watering_status;
  $('temp-range').textContent = s ? `Target: ${s.temp_min}–${s.temp_max} °C` : '';
  $('moisture-range').textContent = s ? `Target: ${s.moisture_min.toFixed(1)}–${s.moisture_max.toFixed(1)}% (${s.source})` : '';
  $('pot-values').textContent = r && !d.error ? `Knobs: ${r.pot_min.toFixed(0)}%, ${r.pot_max.toFixed(0)}%` : '';
  $('updated').textContent = d.updated_at ? 'Last sample: ' + new Date(d.updated_at * 1000).toLocaleString() : 'Waiting for readings';
  fields.auto.disabled = !d.pump_allowed;
  $('lockout').textContent = d.pump_allowed ? 'The pump runs in short bursts, followed by a soak period.' : 'Hardware pump is locked until calibration and wiring are verified.';
  if (!initialized || sync) {
    for (const [k,v] of Object.entries(d.settings)) {
      if (k === 'auto') fields[k].checked = v; else fields[k].value = v;
    }
    sourceUI(); initialized = true;
  }
}
async function refresh() {
  try { const res = await fetch('/api/status'); if (!res.ok) throw Error('Connection unavailable'); render(await res.json()); }
  catch(e) { $('fault').hidden = false; $('fault').textContent = 'Connection lost. Displayed readings may be stale.'; }
}
form.addEventListener('submit', async e => {
  e.preventDefault(); if (!initialized) return;
  const data = {temp_min: +fields.temp_min.value, temp_max: +fields.temp_max.value, moisture_min: +fields.moisture_min.value, moisture_max: +fields.moisture_max.value, source: fields.source.value, auto: fields.auto.checked};
  try {
    const res = await fetch('/api/settings', {method:'POST', headers:{'Content-Type':'application/json','X-Plant-Request':'1'}, body:JSON.stringify(data)});
    const d = await res.json(); if (!res.ok) throw Error(d.error || 'Save failed');
    render(d, true); $('message').textContent = 'Settings saved. Applied at the next sample.';
  } catch(e) { $('message').textContent = e.message; }
});
refresh(); setInterval(refresh, 1000);
