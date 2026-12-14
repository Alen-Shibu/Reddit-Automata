import type { Metadata } from "next";
import "./styles.css";

export const metadata: Metadata = {
  title: "Opportunity Radar",
  description: "Personal freelance and internship tracker",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
