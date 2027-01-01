/* GeekDeal Digest — coletor de analytics de primeira parte (Cloudflare Pages Function).
 *
 * Recebe POST /collect do assets/js/analytics.js, valida e grava no Supabase.
 * Sem cookie, sem IP guardado, sem script de terceiros.
 *
 * O anon key abaixo e publico: ele ja vai para o navegador em assets/supabase.js.
 * A tabela so aceita INSERT por anon; leitura fica restrita ao painel/service role.
 */

const SUPABASE_URL = 'https://dzkbtgipmspwaglangep.supabase.co';
const SUPABASE_ANON_KEY =
  'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImR6a2J0Z2lwbXNwd2FnbGFuZ2VwIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTI0OTE5NzUsImV4cCI6MjEwODA2Nzk3NX0.68cWjxc9tjVmeoPuZjQi75PK4hfWQrc1lX1hiyaZm8M';

const MAX_BODY = 16 * 1024;      // 16 KB por requisicao
const MAX_BATCH = 20;            // o cliente ja manda no maximo 20
const MAX_PATH = 512;
const MAX_REF = 1024;
const MAX_SID = 64;
const MAX_DEAL = 200;
const MAX_STORE = 100;

const TYPES = new Set(['pageview', 'deal_click', 'outbound']);
const UA_CLASSES = new Set(['mobile', 'tablet', 'desktop']);

function clean(value, max) {
  if (typeof value !== 'string') return '';
  // remove controle e corta no tamanho
  return value.replace(/[\u0000-\u001f\u007f]/g, '').slice(0, max);
}

function normalise(raw, country) {
  if (!raw || typeof raw !== 'object') return null;

  const type = clean(raw.type, 32);
  if (!TYPES.has(type)) return null;

  const uaClass = clean(raw.ua_class, 16);

  return {
    type,
    path: clean(raw.path, MAX_PATH),
    ref: clean(raw.ref, MAX_REF),
    sid: clean(raw.sid, MAX_SID),
    ua_class: UA_CLASSES.has(uaClass) ? uaClass : null,
    deal: clean(raw.deal, MAX_DEAL),
    store: clean(raw.store, MAX_STORE),
    country: typeof country === 'string' && /^[A-Z]{2}$/.test(country) ? country : null
  };
}

export async function onRequestPost(context) {
  const { request, env } = context;

  // Corpo grande demais: descarta sem ler
  const declared = Number(request.headers.get('content-length') || '0');
  if (declared > MAX_BODY) return new Response(null, { status: 413 });

  let text;
  try {
    text = await request.text();
  } catch (e) {
    return new Response(null, { status: 400 });
  }
  if (text.length > MAX_BODY) return new Response(null, { status: 413 });

  let payload;
  try {
    payload = JSON.parse(text);
  } catch (e) {
    return new Response(null, { status: 400 });
  }

  const list = Array.isArray(payload && payload.events) ? payload.events.slice(0, MAX_BATCH) : [];
  if (!list.length) return new Response(null, { status: 204 });

  const country = (request.cf && request.cf.country) || null;
  const rows = list.map(function (e) { return normalise(e, country); }).filter(Boolean);
  if (!rows.length) return new Response(null, { status: 204 });

  const base = (env && env.SUPABASE_URL) || SUPABASE_URL;
  const key = (env && env.SUPABASE_ANON_KEY) || SUPABASE_ANON_KEY;

  // Timeout defensivo: se o Supabase demorar, a pagina nao pode ficar esperando.
  let signal;
  try {
    if (typeof AbortSignal !== 'undefined' && AbortSignal.timeout) {
      signal = AbortSignal.timeout(3000);
    }
  } catch (e) { signal = undefined; }

  try {
    const res = await fetch(base + '/rest/v1/analytics_events', {
      method: 'POST',
      headers: {
        apikey: key,
        Authorization: 'Bearer ' + key,
        'Content-Type': 'application/json',
        Prefer: 'return=minimal'
      },
      body: JSON.stringify(rows),
      signal: signal
    });
    if (!res.ok) {
      console.error('[collect] supabase respondeu ' + res.status + ': ' + (await res.text()).slice(0, 300));
    }
  } catch (err) {
    // Nunca devolve erro para a pagina: analytics nao pode quebrar o site.
    console.error('[collect] falha ao gravar: ' + (err && err.message));
  }

  return new Response(null, { status: 204 });
}

// Preflight (o cliente usa application/json, entao o navegador manda OPTIONS em cross-origin;
// same-origin nao precisa, mas responder custa nada).
export async function onRequestOptions() {
  return new Response(null, {
    status: 204,
    headers: {
      'Access-Control-Allow-Methods': 'POST, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type',
      'Access-Control-Max-Age': '86400'
    }
  });
}

// GET /collect: nao e para ser aberto no navegador.
export async function onRequestGet() {
  return new Response('Method Not Allowed', { status: 405, headers: { Allow: 'POST' } });
}
