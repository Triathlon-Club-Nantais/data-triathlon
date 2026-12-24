import { revalidateTag } from "next/cache";
import { COURSE_CACHE_TAG } from "@/lib/api/course-cache";

// Sans garde : purger ne révèle rien et ne coûte qu'une relecture au backend.
export function POST() {
  revalidateTag(COURSE_CACHE_TAG, { expire: 0 });
  return new Response(null, { status: 204 });
}
