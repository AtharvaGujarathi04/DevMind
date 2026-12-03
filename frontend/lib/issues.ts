/** Accepts "123", "#123" or a github.com issue URL. Returns the body for the API or null. */
export function parseIssueInput(raw: string): { issue_number?: number; issue_url?: string } | null {
  const v = raw.trim();
  if (/^#?\d{1,9}$/.test(v)) return { issue_number: Number(v.replace("#", "")) };
  if (/^https:\/\/(www\.)?github\.com\/[^/\s]+\/[^/\s]+\/issues\/\d+\/?$/i.test(v.replace(/[?#].*$/, ""))) return { issue_url: v };
  return null;
}
