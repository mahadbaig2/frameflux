import "./globals.css";
export const metadata = {
  title: "FrameFlux | Video intelligence",
  description: "Monitor and review object tracks in local video.",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
