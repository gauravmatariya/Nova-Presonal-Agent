-- Nova Global Authentication, Device Tracking & Opt-In Encrypted Cloud Sync Schema
-- PostgreSQL / Supabase Migration 001
-- Security Guarantees:
--   1. Strict Row Level Security (RLS) on all tables.
--   2. Users cannot self-promote role to 'owner' (enforced by RLS WITH CHECK + BEFORE trigger).
--   3. Personal messages, memories, and vault secrets are strictly user-scoped and NEVER exposed to owner analytics.
--   4. Owner analytics expose aggregate counts only via SECURITY DEFINER RPC/view.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ─────────────────────────────────────────────────────────────────────
-- Shared Trigger Helpers
-- ─────────────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION public.set_nova_updated_at()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

-- ─────────────────────────────────────────────────────────────────────
-- 1. User Profiles
-- ─────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.nova_profiles (
    id           uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    display_name text NOT NULL DEFAULT '',
    role         text NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'owner')),
    email        text,
    phone        text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    deleted_at   timestamptz
);

CREATE INDEX IF NOT EXISTS idx_nova_profiles_role ON public.nova_profiles(role) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_nova_profiles_created_at ON public.nova_profiles(created_at DESC);

CREATE OR REPLACE FUNCTION public.nova_is_owner()
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.nova_profiles p
        WHERE p.id = auth.uid()
          AND p.role = 'owner'
          AND p.deleted_at IS NULL
    );
$$;

CREATE OR REPLACE FUNCTION public.prevent_nova_role_escalation()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    jwt_role text := current_setting('request.jwt.claim.role', true);
BEGIN
    -- Only PostgreSQL superuser / Supabase service_role may assign or change 'owner' role.
    IF jwt_role IS DISTINCT FROM 'service_role'
       AND current_user NOT IN ('postgres', 'supabase_admin', 'service_role') THEN
        IF TG_OP = 'INSERT' THEN
            IF NEW.role IS DISTINCT FROM 'user' THEN
                RAISE EXCEPTION 'Forbidden: self-assigning privileged role is not allowed'
                    USING ERRCODE = '42501';
            END IF;
        ELSIF TG_OP = 'UPDATE' THEN
            IF NEW.role IS DISTINCT FROM OLD.role THEN
                RAISE EXCEPTION 'Forbidden: role cannot be modified by profile owner'
                    USING ERRCODE = '42501';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_nova_profiles_updated_at ON public.nova_profiles;
CREATE TRIGGER trg_nova_profiles_updated_at
    BEFORE UPDATE ON public.nova_profiles
    FOR EACH ROW
    EXECUTE FUNCTION public.set_nova_updated_at();

DROP TRIGGER IF EXISTS trg_nova_profiles_prevent_role_escalation ON public.nova_profiles;
CREATE TRIGGER trg_nova_profiles_prevent_role_escalation
    BEFORE INSERT OR UPDATE ON public.nova_profiles
    FOR EACH ROW
    EXECUTE FUNCTION public.prevent_nova_role_escalation();

CREATE OR REPLACE FUNCTION public.handle_new_nova_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    INSERT INTO public.nova_profiles (id, display_name, role, email, phone)
    VALUES (
        NEW.id,
        COALESCE(NEW.raw_user_meta_data ->> 'display_name', ''),
        'user',
        NEW.email,
        NEW.phone
    )
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created_nova ON auth.users;
CREATE TRIGGER on_auth_user_created_nova
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION public.handle_new_nova_user();

ALTER TABLE public.nova_profiles ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS nova_profiles_select_own ON public.nova_profiles;
CREATE POLICY nova_profiles_select_own
    ON public.nova_profiles
    FOR SELECT
    TO authenticated
    USING (auth.uid() = id AND deleted_at IS NULL);

DROP POLICY IF EXISTS nova_profiles_insert_own ON public.nova_profiles;
CREATE POLICY nova_profiles_insert_own
    ON public.nova_profiles
    FOR INSERT
    TO authenticated
    WITH CHECK (auth.uid() = id AND role = 'user');

DROP POLICY IF EXISTS nova_profiles_update_own ON public.nova_profiles;
CREATE POLICY nova_profiles_update_own
    ON public.nova_profiles
    FOR UPDATE
    TO authenticated
    USING (auth.uid() = id AND deleted_at IS NULL)
    WITH CHECK (auth.uid() = id AND role = 'user');

-- ─────────────────────────────────────────────────────────────────────
-- 2. Registered Devices & Session Revocation
-- ─────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.nova_devices (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id    text NOT NULL,
    user_id      uuid NOT NULL REFERENCES public.nova_profiles(id) ON DELETE CASCADE,
    platform     text NOT NULL DEFAULT 'windows',
    app_version  text NOT NULL DEFAULT '',
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    revoked_at   timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, device_id)
);

CREATE INDEX IF NOT EXISTS idx_nova_devices_user_seen ON public.nova_devices(user_id, last_seen_at DESC);
CREATE INDEX IF NOT EXISTS idx_nova_devices_last_seen ON public.nova_devices(last_seen_at DESC) WHERE revoked_at IS NULL;

ALTER TABLE public.nova_devices ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS nova_devices_select_own ON public.nova_devices;
CREATE POLICY nova_devices_select_own
    ON public.nova_devices
    FOR SELECT
    TO authenticated
    USING (auth.uid() = user_id);

DROP POLICY IF EXISTS nova_devices_insert_own ON public.nova_devices;
CREATE POLICY nova_devices_insert_own
    ON public.nova_devices
    FOR INSERT
    TO authenticated
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS nova_devices_update_own ON public.nova_devices;
CREATE POLICY nova_devices_update_own
    ON public.nova_devices
    FOR UPDATE
    TO authenticated
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS nova_devices_delete_own ON public.nova_devices;
CREATE POLICY nova_devices_delete_own
    ON public.nova_devices
    FOR DELETE
    TO authenticated
    USING (auth.uid() = user_id);

-- ─────────────────────────────────────────────────────────────────────
-- 3. Opt-In Encrypted Conversations & Messages (Strictly User-Only RLS)
-- ─────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.nova_conversations (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id           uuid NOT NULL REFERENCES public.nova_profiles(id) ON DELETE CASCADE,
    session_id        text NOT NULL,
    title             text NOT NULL DEFAULT '',
    sync_enabled      boolean NOT NULL DEFAULT false,
    encrypted_summary text,
    encryption_iv     text NOT NULL DEFAULT '',
    encryption_tag    text NOT NULL DEFAULT '',
    encryption_algo   text NOT NULL DEFAULT 'AES-256-GCM',
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    deleted_at        timestamptz,
    UNIQUE (user_id, session_id)
);

CREATE INDEX IF NOT EXISTS idx_nova_conversations_user_updated
    ON public.nova_conversations(user_id, updated_at DESC) WHERE deleted_at IS NULL;

DROP TRIGGER IF EXISTS trg_nova_conversations_updated_at ON public.nova_conversations;
CREATE TRIGGER trg_nova_conversations_updated_at
    BEFORE UPDATE ON public.nova_conversations
    FOR EACH ROW
    EXECUTE FUNCTION public.set_nova_updated_at();

ALTER TABLE public.nova_conversations ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS nova_conversations_owner_user_only ON public.nova_conversations;
CREATE POLICY nova_conversations_owner_user_only
    ON public.nova_conversations
    FOR ALL
    TO authenticated
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

CREATE TABLE IF NOT EXISTS public.nova_messages (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id   uuid NOT NULL REFERENCES public.nova_conversations(id) ON DELETE CASCADE,
    user_id           uuid NOT NULL REFERENCES public.nova_profiles(id) ON DELETE CASCADE,
    role              text NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    encrypted_payload text NOT NULL,
    encryption_iv     text NOT NULL DEFAULT '',
    encryption_tag    text NOT NULL DEFAULT '',
    encryption_algo   text NOT NULL DEFAULT 'AES-256-GCM',
    client_message_id text,
    created_at        timestamptz NOT NULL DEFAULT now(),
    deleted_at        timestamptz
);

CREATE INDEX IF NOT EXISTS idx_nova_messages_conv_created
    ON public.nova_messages(conversation_id, created_at ASC) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_nova_messages_user_created
    ON public.nova_messages(user_id, created_at DESC) WHERE deleted_at IS NULL;

ALTER TABLE public.nova_messages ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS nova_messages_user_only ON public.nova_messages;
CREATE POLICY nova_messages_user_only
    ON public.nova_messages
    FOR ALL
    TO authenticated
    USING (auth.uid() = user_id)
    WITH CHECK (
        auth.uid() = user_id
        AND EXISTS (
            SELECT 1
            FROM public.nova_conversations c
            WHERE c.id = conversation_id
              AND c.user_id = auth.uid()
              AND c.sync_enabled = true
              AND c.deleted_at IS NULL
        )
    );

-- ─────────────────────────────────────────────────────────────────────
-- 4. Opt-In Encrypted User Memories (Strictly User-Only RLS)
-- ─────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.nova_user_memories (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid NOT NULL REFERENCES public.nova_profiles(id) ON DELETE CASCADE,
    memory_key      text NOT NULL,
    encrypted_value text NOT NULL,
    encryption_iv   text NOT NULL DEFAULT '',
    encryption_tag  text NOT NULL DEFAULT '',
    encryption_algo text NOT NULL DEFAULT 'AES-256-GCM',
    data_type       text NOT NULL DEFAULT 'general',
    memory_enabled  boolean NOT NULL DEFAULT true,
    temporary_mode  boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    deleted_at      timestamptz,
    UNIQUE (user_id, memory_key)
);

CREATE INDEX IF NOT EXISTS idx_nova_user_memories_user
    ON public.nova_user_memories(user_id, updated_at DESC) WHERE deleted_at IS NULL;

DROP TRIGGER IF EXISTS trg_nova_user_memories_updated_at ON public.nova_user_memories;
CREATE TRIGGER trg_nova_user_memories_updated_at
    BEFORE UPDATE ON public.nova_user_memories
    FOR EACH ROW
    EXECUTE FUNCTION public.set_nova_updated_at();

ALTER TABLE public.nova_user_memories ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS nova_user_memories_user_only ON public.nova_user_memories;
CREATE POLICY nova_user_memories_user_only
    ON public.nova_user_memories
    FOR ALL
    TO authenticated
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

-- ─────────────────────────────────────────────────────────────────────
-- 5. App Releases, Telemetry Events & User Feedback
-- ─────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.nova_app_releases (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    version        text NOT NULL,
    platform       text NOT NULL DEFAULT 'windows',
    channel        text NOT NULL DEFAULT 'stable' CHECK (channel IN ('stable', 'beta', 'nightly')),
    download_url   text NOT NULL DEFAULT '',
    sha256         text NOT NULL DEFAULT '',
    release_notes  text NOT NULL DEFAULT '',
    download_count bigint NOT NULL DEFAULT 0 CHECK (download_count >= 0),
    is_active      boolean NOT NULL DEFAULT true,
    published_at   timestamptz NOT NULL DEFAULT now(),
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (version, platform, channel)
);

ALTER TABLE public.nova_app_releases ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS nova_app_releases_owner_only ON public.nova_app_releases;
CREATE POLICY nova_app_releases_owner_only
    ON public.nova_app_releases
    FOR ALL
    TO authenticated
    USING (public.nova_is_owner())
    WITH CHECK (public.nova_is_owner());

CREATE TABLE IF NOT EXISTS public.nova_telemetry_events (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL REFERENCES public.nova_profiles(id) ON DELETE CASCADE,
    device_id   text NOT NULL DEFAULT '',
    event_type  text NOT NULL,
    platform    text NOT NULL DEFAULT 'windows',
    app_version text NOT NULL DEFAULT '',
    metadata    jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_nova_telemetry_created ON public.nova_telemetry_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_nova_telemetry_type ON public.nova_telemetry_events(event_type, created_at DESC);

ALTER TABLE public.nova_telemetry_events ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS nova_telemetry_user_insert ON public.nova_telemetry_events;
CREATE POLICY nova_telemetry_user_insert
    ON public.nova_telemetry_events
    FOR INSERT
    TO authenticated
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS nova_telemetry_owner_select ON public.nova_telemetry_events;
CREATE POLICY nova_telemetry_owner_select
    ON public.nova_telemetry_events
    FOR SELECT
    TO authenticated
    USING (public.nova_is_owner());

DROP POLICY IF EXISTS nova_telemetry_owner_manage ON public.nova_telemetry_events;
CREATE POLICY nova_telemetry_owner_manage
    ON public.nova_telemetry_events
    FOR DELETE
    TO authenticated
    USING (public.nova_is_owner());

CREATE TABLE IF NOT EXISTS public.nova_feedback (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL REFERENCES public.nova_profiles(id) ON DELETE CASCADE,
    category    text NOT NULL DEFAULT 'general' CHECK (category IN ('bug', 'feature', 'general', 'performance', 'security')),
    rating      integer CHECK (rating IS NULL OR (rating BETWEEN 1 AND 5)),
    message     text NOT NULL,
    app_version text NOT NULL DEFAULT '',
    status      text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'triaged', 'resolved', 'closed')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_nova_feedback_created ON public.nova_feedback(created_at DESC);

DROP TRIGGER IF EXISTS trg_nova_feedback_updated_at ON public.nova_feedback;
CREATE TRIGGER trg_nova_feedback_updated_at
    BEFORE UPDATE ON public.nova_feedback
    FOR EACH ROW
    EXECUTE FUNCTION public.set_nova_updated_at();

ALTER TABLE public.nova_feedback ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS nova_feedback_user_insert ON public.nova_feedback;
CREATE POLICY nova_feedback_user_insert
    ON public.nova_feedback
    FOR INSERT
    TO authenticated
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS nova_feedback_owner_select ON public.nova_feedback;
CREATE POLICY nova_feedback_owner_select
    ON public.nova_feedback
    FOR SELECT
    TO authenticated
    USING (public.nova_is_owner());

DROP POLICY IF EXISTS nova_feedback_owner_update ON public.nova_feedback;
CREATE POLICY nova_feedback_owner_update
    ON public.nova_feedback
    FOR UPDATE
    TO authenticated
    USING (public.nova_is_owner())
    WITH CHECK (public.nova_is_owner());

DROP POLICY IF EXISTS nova_feedback_owner_delete ON public.nova_feedback;
CREATE POLICY nova_feedback_owner_delete
    ON public.nova_feedback
    FOR DELETE
    TO authenticated
    USING (public.nova_is_owner());

-- ─────────────────────────────────────────────────────────────────────
-- 6. Owner-Only Aggregate Analytics RPC & View (Zero Personal Data)
-- ─────────────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION public.get_nova_owner_stats()
RETURNS TABLE (
    total_users          bigint,
    online_users         bigint,
    dau                  bigint,
    wau                  bigint,
    mau                  bigint,
    active_installations bigint,
    total_downloads      bigint,
    new_users_7d         bigint,
    new_users_30d        bigint,
    generated_at         timestamptz
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    jwt_role text := current_setting('request.jwt.claim.role', true);
BEGIN
    IF NOT public.nova_is_owner()
       AND jwt_role IS DISTINCT FROM 'service_role'
       AND current_user NOT IN ('postgres', 'supabase_admin', 'service_role') THEN
        RAISE EXCEPTION 'Forbidden: verified owner access required'
            USING ERRCODE = '42501';
    END IF;

    RETURN QUERY
    SELECT
        (SELECT count(*)::bigint
           FROM public.nova_profiles p
          WHERE p.deleted_at IS NULL) AS total_users,
        (SELECT count(DISTINCT d.user_id)::bigint
           FROM public.nova_devices d
          WHERE d.revoked_at IS NULL
            AND d.last_seen_at >= now() - interval '5 minutes') AS online_users,
        (SELECT count(DISTINCT d.user_id)::bigint
           FROM public.nova_devices d
          WHERE d.revoked_at IS NULL
            AND d.last_seen_at >= now() - interval '1 day') AS dau,
        (SELECT count(DISTINCT d.user_id)::bigint
           FROM public.nova_devices d
          WHERE d.revoked_at IS NULL
            AND d.last_seen_at >= now() - interval '7 days') AS wau,
        (SELECT count(DISTINCT d.user_id)::bigint
           FROM public.nova_devices d
          WHERE d.revoked_at IS NULL
            AND d.last_seen_at >= now() - interval '30 days') AS mau,
        (SELECT count(*)::bigint
           FROM public.nova_devices d
          WHERE d.revoked_at IS NULL) AS active_installations,
        (
            COALESCE((SELECT sum(r.download_count)::bigint FROM public.nova_app_releases r), 0)
            + (SELECT count(*)::bigint FROM public.nova_telemetry_events t WHERE t.event_type = 'app_download')
        ) AS total_downloads,
        (SELECT count(*)::bigint
           FROM public.nova_profiles p
          WHERE p.deleted_at IS NULL
            AND p.created_at >= now() - interval '7 days') AS new_users_7d,
        (SELECT count(*)::bigint
           FROM public.nova_profiles p
          WHERE p.deleted_at IS NULL
            AND p.created_at >= now() - interval '30 days') AS new_users_30d,
        now() AS generated_at;
END;
$$;

CREATE OR REPLACE VIEW public.nova_owner_stats_view AS
SELECT *
FROM public.get_nova_owner_stats()
WHERE public.nova_is_owner();

REVOKE ALL ON public.nova_profiles, public.nova_devices, public.nova_conversations,
              public.nova_messages, public.nova_user_memories, public.nova_app_releases,
              public.nova_telemetry_events, public.nova_feedback FROM anon;
REVOKE ALL ON public.nova_owner_stats_view FROM anon;
GRANT SELECT ON public.nova_owner_stats_view TO authenticated;
GRANT EXECUTE ON FUNCTION public.get_nova_owner_stats() TO authenticated;
