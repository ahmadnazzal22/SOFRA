import { Suspense } from "react";

import { Spinner } from "@/components/ui";
import { BranchDetail } from "./branch-detail";

/**
 * Dynamic route params aren't known at build time, so with `cacheComponents`
 * enabled the client hook that reads them must sit under a Suspense boundary.
 */
export default function BranchDetailPage() {
  return (
    <Suspense
      fallback={
        <div className="card">
          <Spinner large />
        </div>
      }
    >
      <BranchDetail />
    </Suspense>
  );
}
