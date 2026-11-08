-- Narrow SECURITY DEFINER entry points for cross-user writes that RLS would otherwise block.

-- Notify another user. Allowed only when the recipient is the caller or shares an
-- organisation with the caller (e.g. invitation, share, review request).
CREATE FUNCTION app_notify(p_user uuid, p_workspace uuid, p_kind text, p_title text, p_body text,
                           p_link text, p_dedupe text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  IF app_user_id() IS NULL THEN RAISE EXCEPTION 'not authenticated' USING ERRCODE = '28000'; END IF;
  IF p_user <> app_user_id() AND NOT EXISTS (
       SELECT 1 FROM organisation_members a JOIN organisation_members b ON a.organisation_id = b.organisation_id
       WHERE a.user_id = app_user_id() AND b.user_id = p_user) THEN
    RAISE EXCEPTION 'recipient is not in a shared organisation' USING ERRCODE = '42501';
  END IF;
  INSERT INTO notifications (user_id, workspace_id, kind, title, body, link, dedupe_key)
       VALUES (p_user, p_workspace, p_kind, p_title, coalesce(p_body, ''), p_link, p_dedupe)
       ON CONFLICT DO NOTHING;
END $$;

-- Apply a subscription state change confirmed by a verified payment-provider webhook.
-- Only callable by roles granted EXECUTE (qstudio_app); the API calls it solely from
-- signature-verified webhook handlers.
CREATE FUNCTION app_apply_subscription(p_org uuid, p_plan text, p_status text, p_provider text,
                                       p_provider_sub text, p_period_end timestamptz) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE sid uuid;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM plans WHERE id = p_plan) THEN RAISE EXCEPTION 'unknown plan'; END IF;
  UPDATE subscriptions SET status = 'canceled', updated_at = now()
   WHERE organisation_id = p_org AND status <> 'canceled'
     AND (provider_subscription_id IS DISTINCT FROM p_provider_sub);
  SELECT id INTO sid FROM subscriptions WHERE organisation_id = p_org AND provider_subscription_id = p_provider_sub;
  IF sid IS NULL THEN
    INSERT INTO subscriptions (organisation_id, plan_id, status, payment_provider, provider_subscription_id, current_period_end)
         VALUES (p_org, p_plan, p_status, p_provider, p_provider_sub, p_period_end) RETURNING id INTO sid;
  ELSE
    UPDATE subscriptions SET plan_id = p_plan, status = p_status, current_period_end = p_period_end WHERE id = sid;
  END IF;
  IF p_status = 'canceled' AND NOT EXISTS (SELECT 1 FROM subscriptions WHERE organisation_id = p_org AND status <> 'canceled') THEN
    INSERT INTO subscriptions (organisation_id, plan_id, status, payment_provider) VALUES (p_org, 'free', 'active', 'none');
  END IF;
  RETURN sid;
END $$;

-- Record a provider invoice from a verified webhook.
CREATE FUNCTION app_record_invoice(p_org uuid, p_provider text, p_provider_invoice text, p_amount integer,
                                   p_currency text, p_status text, p_raw jsonb) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  INSERT INTO invoices (organisation_id, payment_provider, provider_invoice_id, amount_cents, currency, status, paid_at, raw)
  VALUES (p_org, p_provider, p_provider_invoice, p_amount, p_currency, p_status,
          CASE WHEN p_status = 'paid' THEN now() END, p_raw)
$$;

REVOKE ALL ON FUNCTION app_apply_subscription(uuid, text, text, text, text, timestamptz) FROM PUBLIC;
REVOKE ALL ON FUNCTION app_record_invoice(uuid, text, text, integer, text, text, jsonb) FROM PUBLIC;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'qstudio_app') THEN
    GRANT EXECUTE ON FUNCTION app_apply_subscription(uuid, text, text, text, text, timestamptz) TO qstudio_app;
    GRANT EXECUTE ON FUNCTION app_record_invoice(uuid, text, text, integer, text, text, jsonb) TO qstudio_app;
  END IF;
END $$;

-- The worker decrypts provider credentials (envelope key held only by API/worker) to submit hardware jobs.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'qstudio_worker') THEN
    GRANT SELECT ON provider_credentials TO qstudio_worker;
    GRANT UPDATE (status, last_validation_error) ON provider_credentials TO qstudio_worker;
  END IF;
END $$;
