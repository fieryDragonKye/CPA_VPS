import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';
import { IconSearch, IconShield } from '@/components/ui/icons';
import styles from './CredentialScopePicker.module.scss';

export interface CredentialScopeOption {
  ref: string;
  provider: string;
  label: string;
  kind: 'oauth' | 'apikey';
  file?: string;
  disabled: boolean;
}

export type CredentialScopeCatalog =
  | { status: 'loading' | 'unsupported' | 'error' }
  | { status: 'ready'; credentials: CredentialScopeOption[] };

interface CredentialScopePickerProps {
  catalog: CredentialScopeCatalog;
  restricted: boolean;
  selected: string[];
  onModeChange: (restricted: boolean) => void;
  onSelectionChange: (refs: string[]) => void;
  onRetry: () => void;
  disabled?: boolean;
}

const scopeText = 'config_management.visual.api_keys.scope';

export function CredentialScopePicker({
  catalog,
  restricted,
  selected,
  onModeChange,
  onSelectionChange,
  onRetry,
  disabled,
}: CredentialScopePickerProps) {
  const { t } = useTranslation();
  const id = useId();
  const [query, setQuery] = useState('');
  const ready = catalog.status === 'ready';
  const options = ready ? catalog.credentials : [];
  const queryText = query.trim().toLowerCase();
  const visible = options.filter((option) =>
    [option.label, option.provider, option.file, option.ref.slice(0, 8)]
      .filter(Boolean)
      .join(' ')
      .toLowerCase()
      .includes(queryText)
  );
  const stale = ready ? selected.filter((ref) => !options.some((option) => option.ref === ref)) : [];
  const setChecked = (ref: string, checked: boolean) =>
    onSelectionChange(checked ? [...selected, ref] : selected.filter((item) => item !== ref));

  return (
    <fieldset
      className={styles.picker}
      disabled={disabled}
      aria-describedby={ready || restricted ? `${id}-hint` : undefined}
    >
      <legend className={styles.legend}>
        <IconShield size={17} aria-hidden="true" />
        {t(`${scopeText}.title`)}
      </legend>
      {ready || restricted ? (
        <>
          <div className={styles.modes}>
            {[false, true].map((limited) => (
              <label
                key={String(limited)}
                className={styles.choice}
                data-selected={restricted === limited}
              >
                <input
                  type="radio"
                  name={`${id}-mode`}
                  checked={restricted === limited}
                  onChange={() => onModeChange(limited)}
                  disabled={!ready}
                />
                {t(`${scopeText}.${limited ? 'selected_only' : 'all'}`)}
              </label>
            ))}
          </div>
          <p className={styles.hint} id={`${id}-hint`}>
            {t(`${scopeText}.hint`)}
          </p>
        </>
      ) : null}

      {!ready && (
        <div className={styles.status} role="status">
          {t(`${scopeText}.${catalog.status}`)}
          {catalog.status === 'error' && (
            <Button size="sm" variant="secondary" onClick={onRetry}>
              {t(`${scopeText}.retry`)}
            </Button>
          )}
        </div>
      )}

      {ready && restricted && (
        <div className={styles.roster}>
          <div className={styles.toolbar}>
            <label className={styles.search}>
              <IconSearch size={16} aria-hidden="true" />
              <input
                type="search"
                aria-label={t(`${scopeText}.search`)}
                placeholder={t(`${scopeText}.search`)}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
            <span className={styles.count} aria-live="polite">
              {t(`${scopeText}.selected_count`, { count: selected.length })}
            </span>
          </div>
          <div className={styles.list}>
            {visible.map((option) => {
              const checked = selected.includes(option.ref);
              const identifier = option.file || option.ref.slice(0, 8);
              return (
                <label className={styles.choice} data-selected={checked} key={option.ref}>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={(event) => setChecked(option.ref, event.target.checked)}
                  />
                  <span className={styles.credential}>
                    <span className={styles.name}>{option.label}</span>
                    <span className={styles.detail}>
                      {option.provider} · {option.kind === 'oauth' ? 'OAuth' : 'API Key'} · {identifier}
                    </span>
                  </span>
                  {option.disabled && (
                    <span className={styles.unavailable}>{t(`${scopeText}.disabled`)}</span>
                  )}
                </label>
              );
            })}
            {stale.map((ref) => (
              <label className={styles.choice} data-selected="true" key={ref}>
                <input type="checkbox" checked onChange={() => setChecked(ref, false)} />
                <span className={styles.credential}>
                  <span className={styles.name}>{t(`${scopeText}.missing`)}</span>
                  <span className={styles.detail}>{ref.slice(0, 8)}</span>
                </span>
              </label>
            ))}
            {visible.length === 0 && stale.length === 0 && (
              <span className={styles.status} role="status">
                {t(`${scopeText}.${options.length ? 'no_matches' : 'empty'}`)}
              </span>
            )}
          </div>
          {selected.length === 0 && <p className={styles.hint}>{t(`${scopeText}.required`)}</p>}
        </div>
      )}
    </fieldset>
  );
}
