import { createClient } from '@supabase/supabase-js';

const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL as string;
const supabaseAnonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY as string;

export const supabase = createClient(
  supabaseUrl || 'https://MISSING_URL.supabase.co',
  supabaseAnonKey || 'MISSING_KEY'
);

// Backward-compatible alias for existing imports across the app
export const insforge = supabase;
