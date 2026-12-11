import "./globals.css";

export const metadata = {
  title: "PrepMate AI — Study & Mock Interview Copilot",
  description: "Turn messy notes & JDs into citation-backed Q&A, quizzes, and adaptive mock interviews.",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body className="antialiased min-h-screen bg-slate-950 text-slate-100">
        {children}
      </body>
    </html>
  );
}
