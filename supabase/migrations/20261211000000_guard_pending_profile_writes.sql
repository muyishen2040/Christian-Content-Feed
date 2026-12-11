ALTER TABLE public.user_profiles ADD COLUMN profile_write_token uuid;

-- Reserve a write before inference. Conflict updates preserve the existing profile.
CREATE FUNCTION public.reserve_profile_write(p_user_id uuid)
RETURNS uuid LANGUAGE sql SET search_path = '' AS $$
  INSERT INTO public.user_profiles (user_id, profile_write_token)
  VALUES (p_user_id, pg_catalog.gen_random_uuid())
  ON CONFLICT (user_id) DO UPDATE
    SET profile_write_token = EXCLUDED.profile_write_token
  RETURNING profile_write_token;
$$;

REVOKE ALL ON FUNCTION public.reserve_profile_write(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.reserve_profile_write(uuid) TO service_role;

-- Any consent write, including a completed save, invalidates the reservation.
-- Deleting the profile removes the reservation with the row.
CREATE FUNCTION public.invalidate_profile_write()
RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
  NEW.profile_write_token := NULL;
  RETURN NEW;
END;
$$;

CREATE TRIGGER invalidate_profile_write
BEFORE UPDATE OF consent_to_personalization, consent_keep_text
ON public.user_profiles FOR EACH ROW
EXECUTE FUNCTION public.invalidate_profile_write();
