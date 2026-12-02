import { DetailView } from "@/components/DetailView";

// The Detail View route (BALLOTVIEW_SPEC.md section 9). AppShell redirects to /welcome without a complete profile.
export default async function ContestDetail({ params }: { params: Promise<{ contestId: string }> }) {
  const { contestId } = await params;
  return <DetailView contestId={contestId} />;
}
