-- Passwordless email OTP authentication. Codes are stored only as hashes and
-- are single-use, short-lived auth tokens.
ALTER TABLE auth_tokens DROP CONSTRAINT IF EXISTS auth_tokens_kind_check;
ALTER TABLE auth_tokens ADD CONSTRAINT auth_tokens_kind_check
  CHECK (kind IN ('verify_email','reset_password','email_otp'));
CREATE INDEX IF NOT EXISTS auth_tokens_otp_recent_idx
  ON auth_tokens (user_id, created_at DESC) WHERE kind = 'email_otp';
