import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';
import { Modal } from '@/components/ui/Modal';
import { apiClient } from '@/services/api/client';
import { insightsBase } from '@/services/api/insights';
import { useAuthStore } from '@/stores';
import styles from './EventHistory.module.scss';

type Target = { jail: 'sshd' | 'sshd-password'; ip: string };
type View = {
  rows: Target[];
  total: number;
  page: number;
  audit: (Target & { ts: number; peer: string; result: string })[];
};
type Reply = Partial<View> & { error?: string; token?: string; released?: boolean };

export function SshBans() {
  const { t } = useTranslation();
  const label = (key: string) => t('sshAdmin.' + key, { defaultValue: t('sshAdmin.unknown') });
  const base = useAuthStore((s) => s.apiBase);
  const [view, setView] = useState<View>();
  const [pending, setPending] = useState<Target & { token: string }>();
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const close = () => {
    setPending(undefined);
    setConfirm('');
  };
  async function send(action: 'list' | 'prepare' | 'release', target?: Target, page = 0) {
    if (busy) return;
    setBusy(true);
    setMessage('');
    try {
      const url = insightsBase(base) + 'security/ssh';
      if (new URL(url).origin !== window.location.origin || window.location.protocol !== 'https:')
        throw Error();
      const reply = await apiClient.post<Reply>(
        url,
        action === 'list'
          ? { action, page }
          : action === 'prepare'
            ? { action, ...target }
            : { action, ...pending, confirm },
        { validateStatus: (s) => s === 200 || s === 409, timeout: 22000 }
      );
      if (reply.error) {
        setView(undefined);
        setMessage(label(reply.error));
        return;
      }
      if (action === 'list' && Array.isArray(reply.rows) && Array.isArray(reply.audit)) {
        setView(reply as View);
      } else if (action === 'prepare' && target && reply.token) {
        setPending({ ...target, token: reply.token });
      } else if (action === 'release' && reply.released) {
        setView(undefined);
        setMessage(label('released'));
      } else throw Error();
    } catch {
      setView(undefined);
      setMessage(label(action === 'release' ? 'unknown' : 'unavailable'));
    } finally {
      if (action === 'release') close();
      setBusy(false);
    }
  }
  return (
    <div className={styles.ssh}>
      <div className={styles.heading}>
        <Button
          variant="secondary"
          size="sm"
          disabled={busy}
          onClick={() => void send('list', undefined, view?.page ?? 0)}
        >
          {busy ? '…' : view ? t('insights.refresh') : label('open')}
        </Button>
        {view && (
          <Button variant="ghost" size="sm" disabled={busy} onClick={() => setView(undefined)}>
            {label('hide')}
          </Button>
        )}
      </div>
      {message && <p role="status">{message}</p>}
      {view && (
        <>
          <p>
            {label('scope')} · {view.total}
          </p>
          {view.rows.map((row) => (
            <div className={styles.entry} key={row.jail + row.ip}>
              <code>{row.ip}</code>
              <span>
                {row.jail} · {label(row.jail)}
              </span>
              <Button
                variant="secondary"
                size="sm"
                disabled={busy}
                onClick={() => void send('prepare', row)}
              >
                {label('release')}
              </Button>
            </div>
          ))}
          {(view.page > 0 || view.total > 10) && (
            <div className={styles.pages}>
              <Button
                size="sm"
                variant="secondary"
                disabled={!view.page || busy}
                onClick={() => void send('list', undefined, view.page - 1)}
              >
                {t('insights.previous')}
              </Button>
              {view.page + 1}
              <Button
                size="sm"
                variant="secondary"
                disabled={10 * (view.page + 1) >= view.total || busy}
                onClick={() => void send('list', undefined, view.page + 1)}
              >
                {t('insights.next')}
              </Button>
            </div>
          )}
          <details>
            <summary>
              {label('audit')} · {view.audit.length}
            </summary>
            {view.audit.map((row, i) => (
              <div className={styles.entry} key={i}>
                <time>{new Date(row.ts * 1000).toLocaleString()}</time>
                <span>
                  {label('peer')} {row.peer} → {row.jail} · {row.ip}
                </span>
                <b>{label(row.result)}</b>
              </div>
            ))}
          </details>
        </>
      )}
      <Modal
        open={!!pending}
        onClose={close}
        closeDisabled={busy}
        title={label('release')}
        footer={
          <>
            <Button variant="secondary" disabled={busy} onClick={close}>
              {t('common.cancel')}
            </Button>
            <Button
              variant="danger"
              loading={busy}
              disabled={!pending || pending.ip !== confirm}
              onClick={() => void send('release')}
            >
              {label('release')}
            </Button>
          </>
        }
      >
        <div className={styles.heading}>
          <strong style={{ overflowWrap: 'anywhere' }}>
            {pending?.jail} · {pending?.ip}
          </strong>
          <label htmlFor="ssh-confirm">{label('confirm')}</label>
          <input
            id="ssh-confirm"
            autoComplete="off"
            spellCheck={false}
            maxLength={45}
            disabled={busy}
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
          />
        </div>
      </Modal>
    </div>
  );
}
