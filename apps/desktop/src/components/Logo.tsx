// CORVID mark: a corvid head drawn as a single folded stroke + signal eye.
export function Logo({ size = 30, title = "CORVID" }: { size?: number; title?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" role="img" aria-label={title} fill="none">
      <path
        d="M4.5 21.5C8.6 9.4 19.6 5.6 27.5 9.6L21.6 13l5.9 3.2c-7.2 1.3-12.4 6.1-16.4 11.3l1.2-7.4z"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      <circle cx="20.6" cy="10.9" r="1.35" fill="var(--accent)" />
    </svg>
  );
}
