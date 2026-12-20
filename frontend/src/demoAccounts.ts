/** For the company switch in the top bar, demo mode only. Seeded by scripts/demo_seed.py; the password is in the README. */
export const DEMO_PASSWORD = "demo-pass-123";
export const DEMO_COMPANIES = ["noor", "quds"] as const;
export const demoEmail = (company: string, role: string) => `${role}@${company}.example.com`;
export const showDemoAccounts = import.meta.env.VITE_DEMO_ACCOUNTS === "true";
