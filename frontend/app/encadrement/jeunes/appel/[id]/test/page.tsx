import type { Metadata } from "next";
import { PageShell } from "@/components/layout/PageShell";
import { idDeRoute } from "@/lib/utils/id-de-route";
import { GroupTimedTest } from "@/components/admin/jeunes/GroupTimedTest";

export const metadata: Metadata = { title: "Test chronométré" };

export default async function GroupTimedTestPage({ params }: { params: Promise<{ id: string }> }) {
  const sessionId = idDeRoute((await params).id);

  return (
    <PageShell>
      <GroupTimedTest sessionId={sessionId} />
    </PageShell>
  );
}
