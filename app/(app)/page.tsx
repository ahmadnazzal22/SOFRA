import type { Metadata } from "next";
import { ConversationApp } from "@/app/components/conversation/conversation-app";

export const metadata: Metadata = {
  title: "المحادثة",
  description:
    "اسأل عن طعام، قارن أطباق الفروع بأسعارها، وابنِ طلبك وأكّده في نفس المحادثة.",
};

export default function ConversationPage() {
  return <ConversationApp />;
}
