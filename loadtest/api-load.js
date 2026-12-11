// k6 terheléses teszt: vegyes olvasó forgalom az API-n.
// A küszöbök közvetlenül az SLO-kból jönnek (docs/slo.md): ha a teszt elbukik, a mért
// terhelés mellett az SLO sem teljesülne.
//
//   BASE_URL, API_KEY kötelező; MONITOR_TARGET_URL a figyelt cél (a hálózaton belülről nézve).
import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://127.0.0.1:8000';
const API_KEY = __ENV.API_KEY;
const TARGET = __ENV.MONITOR_TARGET_URL || 'http://demo-target:8000/';
const SUMMARY = __ENV.SUMMARY_PATH || 'k6-summary.json';

export const options = {
  vus: Number(__ENV.VUS || 20),
  duration: __ENV.DURATION || '2m',
  thresholds: {
    http_req_failed: ['rate<0.005'],   // elérhetőség-SLO: ≥ 99,5%
    http_req_duration: ['p(95)<300'],  // latencia-SLO: a kérések ≥ 95%-a 300 ms alatt
    checks: ['rate>0.999'],
  },
};

const params = { headers: { 'X-API-Key': API_KEY, 'Content-Type': 'application/json' } };

export function setup() {
  if (!API_KEY) throw new Error('API_KEY nincs beállítva');
  const res = http.post(
    `${BASE_URL}/monitors`,
    JSON.stringify({ name: `k6-${Date.now()}`, url: TARGET, interval_seconds: Number(__ENV.INTERVAL || 1) }),
    params,
  );
  if (res.status !== 201) throw new Error(`monitor létrehozása sikertelen: ${res.status} ${res.body}`);
  sleep(3); // legyen pár ellenőrzési eredmény, amit olvasni lehet
  return { id: res.json('id') };
}

export default function (data) {
  const r = Math.random();
  let res;
  if (r < 0.4) {
    res = http.get(`${BASE_URL}/monitors`, { ...params, tags: { name: 'GET /monitors' } });
  } else if (r < 0.7) {
    res = http.get(`${BASE_URL}/monitors/${data.id}`, { ...params, tags: { name: 'GET /monitors/{id}' } });
  } else {
    res = http.get(`${BASE_URL}/monitors/${data.id}/checks?limit=50`, {
      ...params,
      tags: { name: 'GET /monitors/{id}/checks' },
    });
  }
  check(res, { 'status 200': (r) => r.status === 200 });
  sleep(0.1);
}

export function teardown(data) {
  http.del(`${BASE_URL}/monitors/${data.id}`, null, params);
}

export function handleSummary(data) {
  const m = data.metrics;
  const line = (k, v) => `  ${k.padEnd(28)} ${v}\n`;
  const text =
    '\nŐrszem k6 összegzés\n' +
    line('kérések', m.http_reqs.values.count) +
    line('kérés/s', m.http_reqs.values.rate.toFixed(1)) +
    line('hibaarány', (m.http_req_failed.values.rate * 100).toFixed(3) + ' %  (küszöb < 0,5 %)') +
    line('p95 válaszidő', m.http_req_duration.values['p(95)'].toFixed(1) + ' ms  (küszöb < 300 ms)') +
    line('medián válaszidő', m.http_req_duration.values.med.toFixed(1) + ' ms') +
    line('max válaszidő', m.http_req_duration.values.max.toFixed(1) + ' ms');
  const jsonText = JSON.stringify(data, null, 2);
  // Clusterben futó k6 pod nem tud fájlt visszaadni: ott a JSON jelölők között a stdout-ra megy.
  if (SUMMARY === 'stdout-json') {
    return { stdout: `${text}-----BEGIN K6 JSON-----\n${jsonText}\n-----END K6 JSON-----\n` };
  }
  return { stdout: text, [SUMMARY]: jsonText };
}
