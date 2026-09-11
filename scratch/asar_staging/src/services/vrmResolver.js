/**
 * Single Authoritative VRM Resource Resolver for Nova
 * ═══════════════════════════════════════════════════════════════════
 * Requirements:
 *   1. Resolve valid model URL in development, packaged, and installed modes.
 *   2. Support custom protocol nova://models/nova.vrm with disk verification.
 *   3. Fall back safely to relative and absolute candidate paths.
 *   4. Isolate errors: if model is missing, fail safely without crashing Nova Core.
 */

export const DEFAULT_VRM_URL = 'nova://models/nova.vrm';

/**
 * Resolves the usable VRM resource URL.
 * Queries Electron main process via contextBridge when available.
 * 
 * @returns {Promise<{ success: boolean, url: string|null, error: string|null }>}
 */
export async function resolveNovaVrmPath() {
  // Desktop environment: query IPC resolver if exposed
  if (typeof window !== 'undefined' && window.novaDesktop?.resolveVrmPath) {
    try {
      const result = await window.novaDesktop.resolveVrmPath();
      if (result && result.success && result.url) {
        return result;
      }
      if (result && !result.success) {
        console.warn('[VRM Resolver] IPC path resolution returned failure:', result.error);
        return result;
      }
    } catch (err) {
      console.warn('[VRM Resolver] Error invoking IPC resolveVrmPath:', err.message);
    }
  }

  // Fallback candidate probe
  const candidates = [
    DEFAULT_VRM_URL,
    './models/nova.vrm',
    '/models/nova.vrm',
    'models/nova.vrm'
  ];

  for (const url of candidates) {
    try {
      const resp = await fetch(url, { method: 'HEAD' });
      if (resp.ok) {
        return { success: true, url, error: null };
      }
    } catch (_) {
      // Continue to next candidate
    }
  }

  // If head requests are blocked or non-functional, default to privileged protocol
  return {
    success: true,
    url: DEFAULT_VRM_URL,
    error: null,
    note: 'Fallback to privileged protocol handler'
  };
}

export default resolveNovaVrmPath;
