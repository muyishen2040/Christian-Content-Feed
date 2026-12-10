# Local Supabase staging

Use a disposable Supabase stack for database integration. Hosted Vercel Previews use fictional mock data. The hosted project first set up under [MUY-46](https://linear.app/muyishen4020/issue/MUY-46) is the target for the [MUY-47 production cutover](deployment.md#repurpose-the-hosted-project-for-production).

## Start local Supabase

Install the Supabase CLI, a Docker-compatible runtime, and the Postgres client. Run these commands from the repo root.

```sh
supabase start
supabase db reset
supabase status
```

The reset targets the local stack by default. Use the API URL and local keys from `supabase status` in `web/.env.local`. Copy `web/.env.example` as a starting point and set:

- `NEXT_PUBLIC_SUPABASE_URL` to the loopback API URL, usually `http://127.0.0.1:54321`.
- `NEXT_PUBLIC_SUPABASE_ANON_KEY` to the local publishable or anon key.
- `SUPABASE_SECRET_KEY` to the local server key. Older local stacks can use `SUPABASE_SERVICE_ROLE_KEY`.
- `NEXT_PUBLIC_FEED_API_MODE=http` and `ENABLE_DATABASE_FEED=true`.
- `FEED_CURSOR_SECRET` to a separate random 32-byte base64 value generated locally.

Seed the disposable database with the fictional local catalog.

```sh
psql -X -v ON_ERROR_STOP=1 'postgresql://postgres:postgres@127.0.0.1:54322/postgres' -f supabase/seed/local_feed.sql
cd web
npm run dev
```

Open `http://localhost:3000`. Check that the five fictional cards paginate and open to the article reader. The feed is labeled as synthetic through the fixture titles. Use synthetic descriptions and accounts for local authentication and personalization tests.

## Verify access and migrations

Run the same SQL suite that [database CI](../.github/workflows/supabase-rls.yml) runs on its own temporary database.

```sh
psql -X -v ON_ERROR_STOP=1 'postgresql://postgres:postgres@127.0.0.1:54322/postgres' \
  -f supabase/tests/rls.sql -f supabase/tests/profile_migration_guard.sql \
  -f supabase/tests/consent.sql -f supabase/tests/testimony_embeddings.sql \
  -f supabase/tests/testimony_retrieval.sql -f supabase/tests/ranked_feed.sql \
  -f supabase/tests/published_story.sql
```

The SQL tests roll back their own fixtures. Reset only a disposable local stack. Keep real user data and production keys in their production environment.

## Hosted staging history

[MUY-46](https://linear.app/muyishen4020/issue/MUY-46) completed the hosted migration, synthetic seed, anonymous sign-in and Preview verification. The [previous hosted runbook](https://github.com/muyishen2040/Christian-Content-Feed/blob/7993079/docs/staging-database.md) records that evidence. Use the current local commands for ongoing test work.
