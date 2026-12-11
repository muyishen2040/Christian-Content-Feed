-- MUY-51: Keep original and display-ready testimony text separately.
-- The public view and metadata-only column grants do not include either field.
ALTER TABLE public.testimonies ADD COLUMN IF NOT EXISTS processed_body text;
