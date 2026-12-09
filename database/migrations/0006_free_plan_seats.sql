-- Product decision: Community organisations may invite up to two collaborators (3 seats)
-- so small research groups can evaluate collaboration before upgrading.
UPDATE plans SET entitlements = jsonb_set(entitlements, '{seats}', '3'::jsonb) WHERE id = 'free';
