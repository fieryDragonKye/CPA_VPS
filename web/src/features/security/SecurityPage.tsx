import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';
import { IconRefreshCw, IconShield } from '@/components/ui/icons';
import { apiClient } from '@/services/api/client';
import { insightsApi, type SecuritySnapshot } from '@/services/api/insights';
import { useAuthStore } from '@/stores';
import shared from '@/features/insights/InsightsPage.module.scss';
import styles from './SecurityPage.module.scss';
import { trend } from './trend';
import { EventHistory } from './EventHistory';

const stamp = (ts: number) => new Date(ts * 1000).toLocaleString();
const hour = (ts: number) =>
  new Date(ts * 1000).toLocaleString([], {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
const counts = ['invalid', 'mismatch', 'limits', 'blocked'] as const;
const plots = ['cpu', 'memory', 'disk'] as const;
const services = [
  'management',
  'api',
  'collector',
  'CPA',
  'Insights',
  'HTTPS',
  'Gateway',
  'Network',
];

export function SecurityPage() {
  const base = useAuthStore((s) => s.apiBase);
  const hasKey = useAuthStore((s) => Boolean(s.managementKey));
  const revision = apiClient.getConnectionRevision();
  return <Workspace key={`${base}:${revision}:${hasKey}`} base={base} revision={revision} />;
}

function Workspace({ base, revision }: { base: string; revision: number }) {
  const [data, setData] = useState<SecuritySnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const request = useRef<AbortController | null>(null);
  const api = useMemo(() => insightsApi(base), [base]);
  const refresh = useCallback(async () => {
    if (request.current || revision !== apiClient.getConnectionRevision()) return;
    const ctrl = new AbortController();
    request.current = ctrl;
    const current = () => !ctrl.signal.aborted && revision === apiClient.getConnectionRevision();
    setBusy(true);
    try {
      const value = await api.security(ctrl.signal);
      if (value.version !== 1 || !Number.isFinite(value.generated)) throw new Error('snapshot');
      if (current()) {
        setData(value);
        setFailed(false);
      }
    } catch {
      if (current()) {
        setFailed(true);
        setData(null);
      }
    } finally {
      if (current()) setBusy(false);
      if (request.current === ctrl) request.current = null;
    }
  }, [api, revision]);
  useEffect(() => {
    void refresh();
    const tick = () => {
      if (document.visibilityState === 'visible') void refresh();
    };
    const timer = window.setInterval(tick, 60000);
    document.addEventListener('visibilitychange', tick);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', tick);
      request.current?.abort();
      request.current = null;
    };
  }, [refresh]);
  return <SecurityOverview data={data} failed={failed} busy={busy} refresh={refresh} />;
}

export function SecurityOverview({
  data,
  busy,
  failed,
  refresh,
}: {
  data: SecuritySnapshot | null;
  busy: boolean;
  failed: boolean;
  refresh: () => void;
}) {
  const { t } = useTranslation();
  const label = (k: string) => t('securityCenter.' + k);
  const [range, setRange] = useState(6);
  const [cursor, setCursor] = useState<number | null>(null);
  const res = data?.resources;
  const events = data?.events;
  const rows = useMemo(
    () =>
      res && data
        ? res.points.filter(([ts]) => ts >= data.generated - range * 3600 && ts <= data.generated)
        : [],
    [data, res, range]
  );
  const lines = useMemo(
    () => plots.map((_, i) => data && trend(rows, (i + 1) as 1 | 2 | 3, data.generated, range)),
    [data, rows, range]
  );
  const selected = cursor === null ? undefined : rows.find(([ts]) => ts === cursor);
  const position = (ts: number) => 1 - (Number(data?.generated) - ts) / (range * 3600);
  const stale = !!data && (data.served - data.generated > 190 || (!!res && data.served - res.ts > 300));
  const states = services.map((id) => (id === 'collector' ? data?.collector : res?.services[id]));
  const healthy = states.filter((v) => v === true).length;
  return (
    <div className={shared.page}>
      <header className={shared.hero}>
        <div>
          <span className={shared.eyebrow}>CPA / SECURITY</span>
          <h1>
            {label('title')}
            <span className={shared.titleDot}>.</span>
          </h1>
          <p>{label('subtitle')}</p>
          <div className={shared.heroMeta} aria-live="polite">
            <span className={styles.badge}>
              <IconShield size={15} />
              {label('readonly')}
            </span>
            {data && (
              <span>
                {label('snapshot')} {stamp(data.generated)}
              </span>
            )}
          </div>
        </div>
        <Button variant="secondary" loading={busy} onClick={refresh}>
          <span className={styles.badge}>
            <IconRefreshCw size={16} />
            {t('insights.refresh')}
          </span>
        </Button>
      </header>
      {(!data || stale || !res || !events || !data.collector) && (
        <div role="status" className={shared.alert}>
          {label(!data ? (failed ? 'offline' : 'loading') : stale ? 'stale' : 'partial')}
        </div>
      )}
      {data && (
        <>
          <div className={styles.section}>
            <h2>{label('events')}</h2>
            <span>{events?.first ? label('first') + ' ' + stamp(events.first) : '—'}</span>
          </div>
          <section className={`${shared.metrics} ${styles.cards}`}>
            {counts.map((key, i) => (
              <article key={key}>
                <span>{label(key)}</span>
                <strong>{events?.[key]?.toLocaleString() ?? '—'}</strong>
                <small>{label(key + 'Help')}</small>
                <i className={styles.accent} data-tone={i} />
              </article>
            ))}
          </section>
          {events?.history && <EventHistory data={data} stale={stale} />}
          <div className={styles.grid}>
            <section className={shared.panel}>
              <div className={styles.section}>
                <h2>{label('trends')}</h2>
                <div role="group" aria-label={t('insights.timeRange')} className={styles.picker}>
                  {[1, 6, 24].map((h) => (
                    <button
                      key={h}
                      aria-pressed={range === h}
                      onClick={() => {
                        setCursor(null);
                        setRange(h);
                      }}
                    >
                      {h}h
                    </button>
                  ))}
                </div>
              </div>
              {plots.map((key, i) => {
                const line = lines[i];
                const unit = (n: number | null) =>
                  n === null
                    ? '—'
                    : n.toLocaleString(undefined, { maximumFractionDigits: 1 }) +
                      (i === 1 ? ' MiB' : '%');
                return (
                  <div className={styles.plot} key={key} data-tone={i}>
                    <div>
                      <b>{label(key)}</b>
                      <strong>
                        {line ? unit(selected ? selected[i + 1] : line.current) : '—'}
                      </strong>
                      {line && (
                        <small>
                          {label('min')} {unit(line.min)} · {label('max')} {unit(line.max)}
                        </small>
                      )}
                    </div>
                    {line ? (
                      <svg
                        viewBox="0 0 600 82"
                        preserveAspectRatio="none"
                        role="img"
                        aria-label={label(key)}
                        onPointerMove={(event) => {
                          const rect = event.currentTarget.getBoundingClientRect();
                          const x = (event.clientX - rect.left) / rect.width;
                          const near = rows.reduce((a, b) =>
                            Math.abs(position(a[0]) - x) < Math.abs(position(b[0]) - x) ? a : b
                          );
                          setCursor(
                            Math.abs(position(near[0]) - x) * range * 3600 <= 125 ? near[0] : null
                          );
                        }}
                        onPointerLeave={() => setCursor(null)}
                      >
                        <path className={styles.lines} d="M0 5H600M0 41H600M0 77H600" />
                        <path d={line.path} />
                        {selected && (
                          <path
                            className={styles.cursor}
                            d={`M${600 * position(selected[0])} 2v78`}
                          />
                        )}
                      </svg>
                    ) : (
                      <p>{label('empty')}</p>
                    )}
                  </div>
                );
              })}
              <div className={styles.axis}>
                <span>{hour(data.generated - range * 3600)}</span>
                <span>{selected ? hour(selected[0]) : label('sampling')}</span>
                <span>{hour(data.generated)}</span>
              </div>
              {rows.length > 1 && (
                <input
                  className={styles.scrub}
                  type="range"
                  min={0}
                  max={rows.length - 1}
                  aria-label={label('trends')}
                  aria-valuetext={stamp(selected?.[0] ?? rows[rows.length - 1][0])}
                  value={selected ? rows.indexOf(selected) : rows.length - 1}
                  onChange={(e) => setCursor(rows[Number(e.target.value)][0])}
                  onBlur={() => setCursor(null)}
                />
              )}
            </section>
            <section className={shared.panel}>
              <div className={styles.section}>
                <h2>{label('services')}</h2>
                <span>
                  {stale ? '—' : healthy} / {services.length}
                </span>
              </div>
              {services.map((id, i) => {
                const state = states[i];
                const kind = stale || state == null ? 'unknown' : state ? 'active' : 'issue';
                return (
                  <div className={styles.service} key={id}>
                    <span>{i < 3 ? label(id) : id}</span>
                    <span data-state={kind}>{label(kind)}</span>
                  </div>
                );
              })}
              <div className={styles.details}>
                <div>
                  {label('errors')}
                  <b>{events?.errors ?? '—'}</b>
                </div>
                <div>
                  {label('alerts')}
                  <b>{res?.alerts ?? '—'}</b>
                </div>
                {!!res?.warnings.length && (
                  <p>
                    {label('pressure')} · {res.warnings.join(', ')}
                  </p>
                )}
                <div>
                  {label('free')}
                  <b>{res ? (res.free / 1024).toFixed(1) + ' GiB' : '—'}</b>
                </div>
                <div>
                  Swap<b>{res ? res.swap + ' MiB' : '—'}</b>
                </div>
              </div>
            </section>
          </div>
          <p className={styles.note}>{label('note')}</p>
        </>
      )}
    </div>
  );
}
