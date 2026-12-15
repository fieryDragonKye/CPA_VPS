import { sha256 } from '@noble/hashes/sha2.js';
import { bytesToHex } from '@noble/hashes/utils.js';

export const API_KEY_SCOPE_FIELD = 'api-key-credential-scopes';
const referencePattern = /^[a-f0-9]{64}$/;

export function apiKeyScopeID(key: string): string {
  return bytesToHex(sha256(new TextEncoder().encode(key.trim())));
}

export function readApiKeyCredentialScopes(raw: unknown): Record<string, string[]> {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
  return Object.fromEntries(
    Object.entries(raw).flatMap(([digest, references]) => {
      if (!referencePattern.test(digest)) return [];
      // Preserve the configured entry even if none of its references can be used.
      const refs: string[] = Array.isArray(references)
        ? references
            .filter((ref): ref is string => typeof ref === 'string')
            .map((ref) => ref.toLowerCase())
            .filter((ref) => referencePattern.test(ref))
        : [];
      return [[digest, [...new Set(refs)]]];
    })
  );
}
