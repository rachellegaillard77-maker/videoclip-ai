import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ClipStudio — Vos vidéos, en format court",
  description: "Transformez vos vidéos en clips verticaux prêts à partager.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="fr">
      <body>{children}</body>
    </html>
  );
}
