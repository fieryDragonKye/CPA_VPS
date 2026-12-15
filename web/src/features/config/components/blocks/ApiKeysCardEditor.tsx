import { memo, useEffect, useId, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';
import { Modal } from '@/components/ui/Modal';
import { IconShield } from '@/components/ui/icons';
import { apiClient } from '@/services/api/client';
import { useAuthStore, useNotificationStore } from '@/stores';
import { apiKeyNameFingerprint, readApiKeyNames, saveApiKeyName } from '../../apiKeyNames';
import { apiKeyScopeID } from '../../apiKeyCredentialScopes';
import { copyToClipboard } from '@/utils/clipboard';
import { makeClientId } from '@/types/visualConfig';
import { generateSecureApiKey } from '@/utils/apiKey';
import { maskApiKey } from '@/utils/format';
import { isValidApiKeyCharset } from '@/utils/validation';
import { ApiKeyStrengthMeter } from './ApiKeyStrengthMeter';
import {
  CredentialScopePicker,
  type CredentialScopeCatalog,
  type CredentialScopeOption,
} from './CredentialScopePicker';
import scopeStyles from './CredentialScopePicker.module.scss';
import styles from './Blocks.module.scss';

interface ApiKeysCardEditorProps {
  value: string;
  scopes: Record<string, string[]>;
  disabled?: boolean;
  onChange: (nextValue: string, nextScopes: Record<string, string[]>) => void;
}

export const ApiKeysCardEditor = memo(function ApiKeysCardEditor(props: ApiKeysCardEditorProps) {
  const apiBase = useAuthStore((state) => state.apiBase);
  return <ScopedApiKeysCardEditor key={apiBase} {...props} apiBase={apiBase} />;
});

function ScopedApiKeysCardEditor({
  value,
  scopes,
  disabled,
  onChange,
  apiBase,
}: ApiKeysCardEditorProps & { apiBase: string }) {
  const [names, setNames] = useState(() => readApiKeyNames(apiBase));
  const [nameValue, setNameValue] = useState('');
  const { t } = useTranslation();
  const showNotification = useNotificationStore((state) => state.showNotification);
  const apiKeys = useMemo(
    () =>
      value
        .split('\n')
        .map((key) => key.trim())
        .filter(Boolean),
    [value]
  );
  const nameFingerprints = useMemo(
    () => apiKeys.map((key) => apiKeyNameFingerprint(apiBase, key)),
    [apiBase, apiKeys]
  );
  const scopeIDs = useMemo(() => apiKeys.map(apiKeyScopeID), [apiKeys]);
  const [apiKeyIds, setApiKeyIds] = useState(() => apiKeys.map(() => makeClientId()));
  const renderApiKeyIds = useMemo(() => {
    if (apiKeyIds.length === apiKeys.length) return apiKeyIds;
    if (apiKeyIds.length > apiKeys.length) return apiKeyIds.slice(0, apiKeys.length);
    return [
      ...apiKeyIds,
      ...Array.from({ length: apiKeys.length - apiKeyIds.length }, () => makeClientId()),
    ];
  }, [apiKeyIds, apiKeys.length]);

  const apiKeyInputId = useId();
  const nameInputId = useId();
  const nameHintId = `${nameInputId}-hint`;
  const apiKeyHintId = `${apiKeyInputId}-hint`;
  const apiKeyErrorId = `${apiKeyInputId}-error`;
  const [modalOpen, setModalOpen] = useState(false);
  const [editingApiKeyId, setEditingApiKeyId] = useState<string | null>(null);
  const [inputValue, setInputValue] = useState('');
  const [formError, setFormError] = useState('');
  const [restricted, setRestricted] = useState(false);
  const [selection, setSelection] = useState<string[]>([]);
  const [catalog, setCatalog] = useState<CredentialScopeCatalog>({ status: 'loading' });
  const [catalogRevision, setCatalogRevision] = useState(0);

  useEffect(() => {
    if (!modalOpen) return;
    const controller = new AbortController();
    void apiClient
      .get<{ credentials: CredentialScopeOption[] }>('/access/credential-scope-options', {
        signal: controller.signal,
      })
      .then((data) => {
        if (controller.signal.aborted) return;
        setCatalog(
          Array.isArray(data?.credentials)
            ? { status: 'ready', credentials: data.credentials }
            : { status: 'error' }
        );
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        const missing =
          typeof error === 'object' && error !== null && 'status' in error && error.status === 404;
        setCatalog({ status: missing ? 'unsupported' : 'error' });
      });
    return () => controller.abort();
  }, [modalOpen, catalogRevision]);

  const prepareScope = (previousScope?: string[]) => {
    setRestricted(previousScope !== undefined);
    setSelection(previousScope ?? []);
    setCatalog({ status: 'loading' });
  };

  const openAddModal = () => {
    prepareScope();
    setNameValue('');
    setEditingApiKeyId(null);
    setInputValue('');
    setFormError('');
    setModalOpen(true);
  };

  const openEditModal = (apiKeyId: string) => {
    const editingIndex = renderApiKeyIds.findIndex((id) => id === apiKeyId);
    if (editingIndex < 0) return;
    prepareScope(scopes[scopeIDs[editingIndex]]);
    const latestNames = readApiKeyNames(apiBase);
    setNames(latestNames);
    setNameValue(latestNames[nameFingerprints[editingIndex]] ?? '');
    setEditingApiKeyId(apiKeyId);
    setInputValue(apiKeys[editingIndex] ?? '');
    setFormError('');
    setModalOpen(true);
  };

  const closeModal = () => {
    setModalOpen(false);
    setInputValue('');
    setEditingApiKeyId(null);
    setFormError('');
  };

  const handleDelete = (apiKeyId: string) => {
    const index = renderApiKeyIds.findIndex((id) => id === apiKeyId);
    if (index < 0) return;
    setApiKeyIds(renderApiKeyIds.filter((id) => id !== apiKeyId));
    const nextKeys = apiKeys.filter((_, i) => i !== index);
    const nextScopes = { ...scopes };
    if (!nextKeys.includes(apiKeys[index])) delete nextScopes[scopeIDs[index]];
    onChange(nextKeys.join('\n'), nextScopes);
  };

  const handleSave = () => {
    const trimmed = inputValue.trim();
    if (!trimmed) {
      setFormError(t('config_management.visual.api_keys.error_empty'));
      return;
    }
    if (!isValidApiKeyCharset(trimmed)) {
      setFormError(t('config_management.visual.api_keys.error_invalid'));
      return;
    }

    const editingIndex = editingApiKeyId
      ? renderApiKeyIds.findIndex((id) => id === editingApiKeyId)
      : -1;
    if (editingApiKeyId !== null && editingIndex < 0) return;
    if (trimmed !== apiKeys[editingIndex] && apiKeys.includes(trimmed)) {
      setFormError(t('config_management.visual.api_keys.scope.duplicate_key'));
      return;
    }
    if (restricted && selection.length === 0) return;
    const nextKeys =
      editingApiKeyId === null
        ? [...apiKeys, trimmed]
        : apiKeys.map((key, idx) => (idx === editingIndex ? trimmed : key));
    if (!saveApiKeyName(apiBase, trimmed, nameValue)) {
      setFormError(t('config_management.visual.api_keys.name_save_error'));
      return;
    }
    setNames(readApiKeyNames(apiBase));
    // Retain old fingerprints: configuration edits can still be discarded or fail to save.
    if (editingApiKeyId === null) {
      setApiKeyIds([...renderApiKeyIds, makeClientId()]);
    }
    const nextScopes = { ...scopes };
    const previousKey = apiKeys[editingIndex];
    const nextID = apiKeyScopeID(trimmed);
    if (previousKey && previousKey !== trimmed && !nextKeys.includes(previousKey)) {
      delete nextScopes[scopeIDs[editingIndex]];
    }
    if (restricted) nextScopes[nextID] = selection;
    else delete nextScopes[nextID];
    onChange(nextKeys.join('\n'), nextScopes);
    closeModal();
  };

  const handleCopy = async (apiKey: string) => {
    const copied = await copyToClipboard(apiKey);
    showNotification(
      t(copied ? 'notification.link_copied' : 'notification.copy_failed'),
      copied ? 'success' : 'error'
    );
  };

  const handleGenerate = () => {
    setInputValue(generateSecureApiKey());
    setFormError('');
  };

  return (
    <div className={styles.apiKeys}>
      <div className={styles.apiKeysHeader}>
        <div className={styles.apiKeysCopy}>
          <span className={styles.apiKeysTitle}>
            {t('config_management.visual.api_keys.label')}
          </span>
          <span className={styles.apiKeysHint}>{t('config_management.visual.api_keys.hint')}</span>
        </div>
        <Button size="sm" className={scopeStyles.action} onClick={openAddModal} disabled={disabled}>
          {t('config_management.visual.api_keys.add')}
        </Button>
      </div>

      {apiKeys.length === 0 ? (
        <div className={styles.emptyState}>{t('config_management.visual.api_keys.empty')}</div>
      ) : (
        <ol className={styles.apiKeyList}>
          {apiKeys.map((key, index) => (
            <li key={renderApiKeyIds[index] ?? `${key}-${index}`} className={styles.apiKeyRow}>
              <span className={styles.apiKeyIndex}>#{index + 1}</span>
              <span className={styles.apiKeyMeta}>
                <span className={styles.apiKeyName}>
                  {names[nameFingerprints[index]] ??
                    t('config_management.visual.api_keys.input_label')}
                </span>
                <span className={styles.apiKeyValue}>{maskApiKey(String(key || ''))}</span>
                {scopes[scopeIDs[index]] !== undefined && (
                  <span className={scopeStyles.count}>
                    <IconShield size={13} aria-hidden="true" />
                    {t('config_management.visual.api_keys.scope.bound_count', {
                      count: scopes[scopeIDs[index]].length,
                    })}
                  </span>
                )}
              </span>
              <span className={styles.apiKeyActions}>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => handleCopy(key)}
                  disabled={disabled}
                >
                  {t('common.copy')}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => openEditModal(renderApiKeyIds[index] ?? '')}
                  disabled={disabled}
                >
                  {t('config_management.visual.common.edit')}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className={styles.apiKeyDelete}
                  onClick={() => handleDelete(renderApiKeyIds[index] ?? '')}
                  disabled={disabled}
                >
                  {t('config_management.visual.common.delete')}
                </Button>
              </span>
            </li>
          ))}
        </ol>
      )}

      <Modal
        open={modalOpen}
        width={600}
        className={scopeStyles.dialog}
        onClose={closeModal}
        title={
          editingApiKeyId !== null
            ? t('config_management.visual.api_keys.edit_title')
            : t('config_management.visual.api_keys.add_title')
        }
        footer={
          <>
            <Button variant="secondary" onClick={closeModal} disabled={disabled}>
              {t('config_management.visual.common.cancel')}
            </Button>
            <Button
              className={scopeStyles.action}
              onClick={handleSave}
              disabled={disabled || (restricted && selection.length === 0)}
            >
              {editingApiKeyId !== null
                ? t('config_management.visual.common.update')
                : t('config_management.visual.common.add')}
            </Button>
          </>
        }
      >
        <div className="form-group">
          <label htmlFor={nameInputId}>{t('config_management.visual.api_keys.name_label')}</label>
          <input
            id={nameInputId}
            className="input"
            value={nameValue}
            onChange={(event) => setNameValue(event.target.value)}
            placeholder={t('config_management.visual.api_keys.name_placeholder')}
            aria-describedby={nameHintId}
            disabled={disabled}
          />
          <div id={nameHintId} className="hint">
            {t('config_management.visual.api_keys.name_hint')}
          </div>
        </div>
        <div className="form-group">
          <label htmlFor={apiKeyInputId}>
            {t('config_management.visual.api_keys.input_label')}
          </label>
          <div className={styles.apiKeyModalInputRow}>
            <input
              id={apiKeyInputId}
              className="input"
              placeholder={t('config_management.visual.api_keys.input_placeholder')}
              value={inputValue}
              onChange={(e) => setInputValue(e.target.value)}
              disabled={disabled}
              aria-describedby={formError ? `${apiKeyErrorId} ${apiKeyHintId}` : apiKeyHintId}
              aria-invalid={Boolean(formError)}
            />
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={handleGenerate}
              disabled={disabled}
            >
              {t('config_management.visual.api_keys.generate')}
            </Button>
          </div>
          <ApiKeyStrengthMeter value={inputValue} />
          <div id={apiKeyHintId} className="hint">
            {t('config_management.visual.api_keys.input_hint')}
          </div>
          {formError && (
            <div id={apiKeyErrorId} className="error-box">
              {formError}
            </div>
          )}
        </div>
        <CredentialScopePicker
          catalog={catalog}
          restricted={restricted}
          selected={selection}
          onModeChange={setRestricted}
          onSelectionChange={setSelection}
          onRetry={() => {
            setCatalog({ status: 'loading' });
            setCatalogRevision((revision) => revision + 1);
          }}
          disabled={disabled}
        />
      </Modal>
    </div>
  );
}
