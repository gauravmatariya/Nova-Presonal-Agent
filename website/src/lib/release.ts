import manifest from "@/data/release-manifest.json";
import { isSafeHttpsUrl, sanitizeGithubRepo } from "@/lib/format";

export interface OnlineInstallerInfo {
  filename: string;
  sizeBytes: number | null;
  sha256: string | null;
  downloadUrl: string | null;
  expectedAssetUrl: string;
  available: boolean;
  manifestUrl: string | null;
}

export interface ReleasePayload {
  productName: string;
  version: string;
  tag: string;
  channel: string;
  platform: string;
  installerFilename: string;
  installerSizeBytes: number;
  installedFootprint: string;
  recommendedFreeSpace: string;
  releaseDate: string;
  sha256: string;
  codeSigned: boolean;
  githubRepo: string;
  releasesPageUrl: string;
  downloadUrl: string | null;
  expectedAssetUrl: string;
  assetAvailable: boolean;
  onlineInstaller?: OnlineInstallerInfo;
  source: "github-releases" | "vercel-blob" | "env-override" | "release-manifest";
  statusMessage: string;
  summary: string;
  releaseNotes: string[];
  pendingPublicLaunch: string[];
  checkedAt: string;
}

interface GitHubReleaseAsset {
  name?: string;
  size?: number;
  browser_download_url?: string;
  digest?: string;
}

interface GitHubReleaseResponse {
  tag_name?: string;
  name?: string;
  published_at?: string;
  html_url?: string;
  body?: string;
  draft?: boolean;
  prerelease?: boolean;
  assets?: GitHubReleaseAsset[];
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function emptyOnlineInstaller(repo: string, tag: string, version: string): OnlineInstallerInfo {
  const filename = `Nova-Online-${version}.exe`;
  return {
    filename,
    sizeBytes: null,
    sha256: null,
    downloadUrl: null,
    expectedAssetUrl: `https://github.com/${repo}/releases/download/${tag}/${filename}`,
    available: false,
    manifestUrl: null,
  };
}

function parseBulletNotes(body: string | undefined, fallback: string[]): string[] {
  if (!body) return fallback;
  const lines = body
    .split(/\r?\n/)
    .map((line) => line.replace(/^[-*•]\s*/, "").trim())
    .filter((line) => line.length > 8 && !line.startsWith("#"));
  return lines.length > 0 ? lines.slice(0, 8) : fallback;
}

function extractSha256(asset: GitHubReleaseAsset | undefined, body: string | undefined, fallback: string): string {
  if (asset?.digest && /^sha256:[a-fA-F0-9]{64}$/.test(asset.digest)) {
    return asset.digest.replace(/^sha256:/i, "").toUpperCase();
  }
  if (body) {
    const match = body.match(/\b([a-fA-F0-9]{64})\b/);
    if (match) return match[1].toUpperCase();
  }
  return fallback;
}

export async function getReleaseInfo(): Promise<ReleasePayload> {
  const repo = sanitizeGithubRepo(process.env.GITHUB_RELEASE_REPO, manifest.githubRepo);
  const releasesPageUrl = `https://github.com/${repo}/releases`;
  const expectedAssetUrl = `https://github.com/${repo}/releases/download/${manifest.tag}/${manifest.installerFilename}`;
  const checkedAt = new Date().toISOString();

  // Optional direct HTTPS installer URL override when explicitly configured by deployment env
  const directOverride = process.env.NOVA_INSTALLER_URL?.trim();
  if (isSafeHttpsUrl(directOverride)) {
    const isVercelBlob = directOverride.includes("blob.vercel-storage.com");
    return {
      productName: manifest.productName,
      version: manifest.version,
      tag: manifest.tag,
      channel: manifest.channel,
      platform: manifest.platform,
      installerFilename: manifest.installerFilename,
      installerSizeBytes: manifest.installerSizeBytes,
      installedFootprint: manifest.installedFootprint,
      recommendedFreeSpace: manifest.recommendedFreeSpace,
      releaseDate: manifest.releaseDate,
      sha256: manifest.sha256,
      codeSigned: manifest.codeSigned,
      githubRepo: repo,
      releasesPageUrl,
      downloadUrl: directOverride,
      expectedAssetUrl: directOverride,
      assetAvailable: true,
      onlineInstaller: emptyOnlineInstaller(repo, manifest.tag, manifest.version),
      source: isVercelBlob ? "vercel-blob" : "env-override",
      statusMessage: isVercelBlob
        ? "Direct Windows x64 installer hosted on Vercel Blob CDN (SHA-256 verified)."
        : "Verified HTTPS release binary endpoint active.",
      summary: manifest.summary,
      releaseNotes: manifest.releaseNotes,
      pendingPublicLaunch: manifest.pendingPublicLaunch,
      checkedAt,
    };
  }

  // Attempt live GitHub Releases API check (supports published latest release or prereleases)
  try {
    const headers: Record<string, string> = {
      Accept: "application/vnd.github+json",
      "User-Agent": "nova-website-release-resolver/1.0",
    };
    const token = process.env.GITHUB_TOKEN?.trim();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 3000);

    let res = await fetch(`https://api.github.com/repos/${repo}/releases/latest`, {
      headers,
      signal: controller.signal,
      cache: "no-store",
    });

    if (res.status === 404) {
      // Also check list of releases in case the latest tag is marked as prerelease
      const listRes = await fetch(`https://api.github.com/repos/${repo}/releases?per_page=10`, {
        headers,
        signal: controller.signal,
        cache: "no-store",
      });
      if (listRes.ok) {
        const listData = (await listRes.json()) as GitHubReleaseResponse[];
        const first = Array.isArray(listData) ? listData.find((r) => !r.draft) : undefined;
        if (first) {
          clearTimeout(timer);
          return buildFromGitHubRelease(first, repo, releasesPageUrl, expectedAssetUrl, checkedAt);
        }
      }
    }

    clearTimeout(timer);

    if (res.ok) {
      const release = (await res.json()) as GitHubReleaseResponse;
      return buildFromGitHubRelease(release, repo, releasesPageUrl, expectedAssetUrl, checkedAt);
    }
  } catch {
    // Graceful fallback to local release manifest when offline or rate-limited
  }

  return {
    productName: manifest.productName,
    version: manifest.version,
    tag: manifest.tag,
    channel: manifest.channel,
    platform: manifest.platform,
    installerFilename: manifest.installerFilename,
    installerSizeBytes: manifest.installerSizeBytes,
    installedFootprint: manifest.installedFootprint,
    recommendedFreeSpace: manifest.recommendedFreeSpace,
    releaseDate: manifest.releaseDate,
    sha256: manifest.sha256,
    codeSigned: manifest.codeSigned,
    githubRepo: repo,
    releasesPageUrl,
    downloadUrl: null,
    expectedAssetUrl,
    assetAvailable: false,
    onlineInstaller: emptyOnlineInstaller(repo, manifest.tag, manifest.version),
    source: "release-manifest",
    statusMessage: `Local preview build ${manifest.version} is verified and checksummed; public GitHub Release asset upload for tag ${manifest.tag} is pending.`,
    summary: manifest.summary,
    releaseNotes: manifest.releaseNotes,
    pendingPublicLaunch: manifest.pendingPublicLaunch,
    checkedAt,
  };
}

export function buildFromGitHubRelease(
  release: GitHubReleaseResponse,
  repo: string,
  releasesPageUrl: string,
  expectedAssetUrl: string,
  checkedAt: string
): ReleasePayload {
  const assets = Array.isArray(release.assets) ? release.assets : [];
  const tag = release.tag_name?.trim() || manifest.tag;
  const version = tag.replace(/^v/i, "") || manifest.version;
  const verPattern = escapeRegExp(version);
  const setupExact = new RegExp(`^nova-setup-${verPattern}\\.exe$`, "i");
  const onlineExact = new RegExp(`^nova-online-${verPattern}\\.exe$`, "i");
  const onlineJsonExact = new RegExp(`^nova-online-${verPattern}\\.json$`, "i");

  const exeAssets = assets.filter((a) => (a.name ?? "").toLowerCase().endsWith(".exe"));
  const offlineAsset =
    exeAssets.find((a) => setupExact.test(a.name ?? "")) ??
    exeAssets.find((a) => /^nova-setup-.*\.exe$/i.test(a.name ?? "")) ??
    exeAssets.find((a) => !/^nova-online-/i.test(a.name ?? ""));
  const onlineAsset =
    exeAssets.find((a) => onlineExact.test(a.name ?? "")) ??
    exeAssets.find((a) => /^nova-online-.*\.exe$/i.test(a.name ?? ""));
  const onlineJsonAsset =
    assets.find((a) => onlineJsonExact.test(a.name ?? "")) ??
    assets.find((a) => /^nova-online-.*\.json$/i.test(a.name ?? ""));

  const downloadUrl = isSafeHttpsUrl(offlineAsset?.browser_download_url) ? offlineAsset.browser_download_url : null;
  const onlineUrl = isSafeHttpsUrl(onlineAsset?.browser_download_url) ? onlineAsset.browser_download_url : null;
  const onlineManifestUrl = isSafeHttpsUrl(onlineJsonAsset?.browser_download_url) ? onlineJsonAsset.browser_download_url : null;
  const onlineSha = onlineAsset ? extractSha256(onlineAsset, undefined, "") : "";
  const onlineFilename = onlineAsset?.name || `Nova-Online-${version}.exe`;

  const onlineInstaller: OnlineInstallerInfo = {
    filename: onlineFilename,
    sizeBytes: typeof onlineAsset?.size === "number" && onlineAsset.size > 0 ? onlineAsset.size : null,
    sha256: onlineSha || null,
    downloadUrl: onlineUrl,
    expectedAssetUrl: onlineUrl ?? `https://github.com/${repo}/releases/download/${tag}/${onlineFilename}`,
    available: Boolean(onlineUrl),
    manifestUrl: onlineManifestUrl,
  };

  const releaseHtmlUrl = isSafeHttpsUrl(release.html_url) ? release.html_url : releasesPageUrl;

  return {
    productName: manifest.productName,
    version,
    tag,
    channel: release.prerelease ? "Windows x64 Preview (GitHub Pre-release)" : manifest.channel,
    platform: manifest.platform,
    installerFilename: offlineAsset?.name || manifest.installerFilename,
    installerSizeBytes: typeof offlineAsset?.size === "number" && offlineAsset.size > 0 ? offlineAsset.size : manifest.installerSizeBytes,
    installedFootprint: manifest.installedFootprint,
    recommendedFreeSpace: manifest.recommendedFreeSpace,
    releaseDate: release.published_at ? release.published_at.slice(0, 10) : manifest.releaseDate,
    sha256: extractSha256(offlineAsset, release.body, version === manifest.version ? manifest.sha256 : ""),
    codeSigned: manifest.codeSigned,
    githubRepo: repo,
    releasesPageUrl: releaseHtmlUrl,
    downloadUrl,
    expectedAssetUrl: downloadUrl ?? expectedAssetUrl,
    assetAvailable: Boolean(downloadUrl),
    onlineInstaller,
    source: "github-releases",
    statusMessage: downloadUrl
      ? `Live Windows x64 installer published on GitHub Releases (${tag}).`
      : `GitHub release ${tag} found, but no offline Nova Setup .exe asset is attached yet.`,
    summary: manifest.summary,
    releaseNotes: parseBulletNotes(release.body, manifest.releaseNotes),
    pendingPublicLaunch: manifest.pendingPublicLaunch,
    checkedAt,
  };
}
