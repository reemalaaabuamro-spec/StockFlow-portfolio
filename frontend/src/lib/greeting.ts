/** "Good morning, Reem": the first word of the name, and the part of the day in the browser's own time. */
export function greeting(name: string, now: Date = new Date()) {
  const hour = now.getHours();
  const part = hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening";
  return `Good ${part}, ${name.trim().split(/\s+/)[0]}`;
}
