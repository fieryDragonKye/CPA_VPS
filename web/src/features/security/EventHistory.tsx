import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';
import type { SecuritySnapshot } from '@/services/api/insights';
import shared from '@/features/insights/InsightsPage.module.scss';
import styles from './EventHistory.module.scss';
import { SshBans } from './SshBans';

const tabs = ['access', 'anomalies', 'limits', 'api'] as const;
const pageSize = 8;
const time = (value: number) => new Date(value * 1000).toLocaleString();

export function EventHistory({ data, stale }: { data: SecuritySnapshot; stale: boolean }) {
  const { t } = useTranslation();
  const label = (k: string) => t('securityHistory.' + k);
  const [tab, setTab] = useState<(typeof tabs)[number]>('access');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(0);
  const events = data.events;
  const history = events?.history;
  if (!history) return null;
  const filtered = history[tab].filter((row) => row.source.includes(query.trim().toLowerCase()));
  const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const current = Math.min(page, pages - 1);
  const source = (value: string) => {
    setQuery(value);
    setPage(0);
  };
  return (
    <section className={shared.panel + ' ' + styles.history}>
      <div className={styles.heading}>
        <div role="group" aria-label={label('access')} className={styles.tabs}>
          {tabs.map((id) => (
            <button
              key={id}
              aria-pressed={tab === id}
              onClick={() => {
                setTab(id);
                setPage(0);
              }}
            >
              {label(id)}
            </button>
          ))}
        </div>
        <input
          type="search"
          autoComplete="off"
          maxLength={12}
          aria-label={label('search')}
          placeholder={label('search')}
          value={query}
          onChange={(e) => source(e.target.value)}
        />
      </div>
      {tab === 'limits' && (
        <div className={styles.stats}>
          <b>{label('ssh')}</b>
          {['sshd', 'sshd-password'].map((jail) => (
            <span key={jail}>
              {jail} <strong>{stale ? '—' : (data.ssh?.[jail] ?? '—')}</strong>
            </span>
          ))}
          <small>{label('historical')}</small>
        </div>
      )}
      {tab === 'limits' && <SshBans />}
      {tab === 'api' && (
        <div className={styles.stats}>
          <span>
            {label('api_match')} <strong>{events.matches ?? '—'}</strong>
          </span>
          <span>
            {label('api_missing')} <strong>{events.missing ?? '—'}</strong>
          </span>
          <span>
            {label('api_mismatch')} <strong>{events.mismatch}</strong>
          </span>
          <small>{label('precheck')}</small>
        </div>
      )}
      <p className={styles.hint}>
        {label('scope')} {history.truncated && label('sample')}
      </p>
      <div className={styles.scroll}>
        <table>
          <thead>
            <tr>
              {['time', 'source', 'result', 'hits', 'retry'].map((key) => (
                <th key={key}>{label(key)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.slice(current * pageSize, (current + 1) * pageSize).map((row) => {
              const tone =
                row.kind.endsWith('_verified') || row.kind === 'api_match'
                  ? 'ok'
                  : row.kind.endsWith('_missing')
                    ? 'neutral'
                    : 'warn';
              return (
                <tr key={row.ts + row.kind + row.source}>
                  <td data-label={label('time')}>{time(row.ts)}</td>
                  <td data-label={label('source')}>
                    <button
                      onClick={() => source(query === row.source ? '' : row.source)}
                      aria-pressed={query === row.source}
                    >
                      {row.source}
                    </button>
                  </td>
                  <td data-label={label('result')}>
                    <span data-tone={tone}>{label(row.kind)}</span>
                  </td>
                  <td data-label={label('hits')}>{row.hits.toLocaleString()}</td>
                  <td data-label={label('retry')}>{row.retry ? time(row.retry) : '—'}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!filtered.length && (
          <p role="status" className={styles.empty}>
            {label('empty')}
          </p>
        )}
      </div>
      {pages > 1 && (
        <div className={styles.pages}>
          <Button
            size="sm"
            variant="secondary"
            disabled={!current}
            onClick={() => setPage(current - 1)}
          >
            {t('insights.previous')}
          </Button>
          {current + 1} / {pages}
          <Button
            size="sm"
            variant="secondary"
            disabled={current + 1 >= pages}
            onClick={() => setPage(current + 1)}
          >
            {t('insights.next')}
          </Button>
        </div>
      )}
    </section>
  );
}
