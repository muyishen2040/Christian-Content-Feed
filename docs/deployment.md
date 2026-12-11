# Vercel deployment

Deploy the web app as a Next.js project with `web` as its Root Directory. The Git integration deploys branch previews and updates Production from `main`.

## Configure environments

1. Set the framework to Next.js, the package manager to npm, and the Production branch to `main`.
2. Use fictional data on Vercel Preview. Run database integration against [local Supabase](staging-database.md).
3. Set hosted database credentials in Vercel Production only. Use a separate server key and bind the connection to the exact production project ref.
4. Choose deployment protection for the intended audience. Public deployments can be opened by anyone with the URL. Protected ones require access.

See [Vercel's Git integration](https://vercel.com/docs/git) and [deployment protection](https://vercel.com/docs/deployment-protection). For the separate inference service, see [embedding service](embedding-service.md).

## Verify a Preview

Open the branch Preview on two phones and check the layout with fictional stories. Check database access and isolation on the local stack.

Run the **Vercel Preview Smoke** GitHub Actions workflow with the HTTPS Preview URL. For a protected Preview, store the automation bypass token in the GitHub Actions secret `VERCEL_AUTOMATION_BYPASS_SECRET`. Keep `VERCEL_ALLOWED_PREVIEW_HOST` set to the exact Preview hostname, without a scheme. The smoke test sends the token only to that host and does not follow redirects. [Vercel's automation bypass guide](https://vercel.com/docs/deployment-protection/methods-to-bypass-deployment-protection)

## Repurpose the hosted project for Production

1. Complete the local checks and inventory the hosted project from [MUY-46](https://linear.app/muyishen4020/issue/MUY-46). Take a protected backup and verify the recovery steps. Preserve the existing migration ledger. Identify approved stories, drafts, synthetic fixtures, and test accounts.
2. Confirm the exact articles and text versions permitted for public display. Keep unpublished items out of the feed. Resolve verified test records using a reviewed cleanup plan. Keep public anonymous sign-in disabled for the guest browsing rollout until consent and safety work is ready.
3. Clear Supabase credentials and database-feed flags from all Vercel Preview scopes, including branch overrides. Retire the old database-backed Preview deployments and revoke their server keys. Existing deployments keep their original environment. [Vercel's rotation guide](https://vercel.com/docs/environment-variables/rotating-secrets)
4. Rename the existing hosted project for Production and record its ref. Verify the migration ledger before applying any outstanding reviewed migrations. Keep resets and synthetic seeds on the local stack.
5. Set `SUPABASE_PRODUCTION_PROJECT_REF`, `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, and a fresh `SUPABASE_SECRET_KEY` in Vercel Production. Generate a separate 32-byte base64 `FEED_CURSOR_SECRET`, set `NEXT_PUBLIC_FEED_API_MODE=http` and `ENABLE_DATABASE_FEED=true`, then redeploy.
6. From a fresh browser, verify guest pagination, approved article text, and publisher links. Confirm drafts and fictional fixtures stay out of the feed and a new Preview starts in mock mode. Record the deployment and checks in [MUY-47](https://linear.app/muyishen4020/issue/MUY-47).

## Roll back

If Production needs to pause, disable `ENABLE_DATABASE_FEED`, set `NEXT_PUBLIC_FEED_API_MODE=mock`, and redeploy with the current production configuration. Use the protected backup and a reviewed forward migration for database recovery.
