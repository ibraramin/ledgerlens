import { LinkButton } from "./dashboard/LinkButton";

export default function NotFoundPage() {
  return (
    <section className="p-6">
      <h1 className="text-xl font-semibold">Page not found</h1>
      <p className="mt-2 text-sm text-muted">The page you were looking for doesn't exist.</p>
      <div className="mt-5 flex flex-wrap items-center gap-2">
        <LinkButton to="/">Back to dashboard</LinkButton>
        <LinkButton to="/search" variant="secondary">
          Search documents
        </LinkButton>
      </div>
    </section>
  );
}
