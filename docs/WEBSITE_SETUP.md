# NOVA AI — Official Website Setup (`website/`)

## 1. Local Development & Build Verification
```powershell
Set-Location "G:\Nova Presonal Agent\website"
npm.cmd install
npm.cmd run lint
npm.cmd run build
```

## 2. Environment Variables (`.env.local` / Vercel Dashboard)
| Variable | Purpose | Required? |
|---|---|---|
| `NEXT_PUBLIC_SITE_URL` | Canonical base URL for `sitemap.xml` and OpenGraph | Recommended in prod |
| `GITHUB_RELEASE_REPO` | GitHub `owner/repo` queried by `/api/release` (`gauravmatariya/nova-releases`) | Optional (defaults to manifest) |
| `NOVA_INSTALLER_URL` | Direct HTTPS installer URL override | Optional |
| `GITHUB_TOKEN` | Raises GitHub Releases API rate limits on server | Optional |
| `NEXT_PUBLIC_SUPABASE_URL` | Enables hosted Supabase sign-in portal on `/signin` | Optional (for cloud auth) |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Public anon key paired with Supabase RLS | Optional (for cloud auth) |

Never expose `SUPABASE_SERVICE_ROLE_KEY` or personal desktop `.env` keys in `NEXT_PUBLIC_*` variables.

## 3. Deploying to Vercel
```powershell
Set-Location "G:\Nova Presonal Agent\website"
npx.cmd vercel --prod
```
Ensure Vercel Root Directory is set to `website` if connecting via GitHub repository integration.
