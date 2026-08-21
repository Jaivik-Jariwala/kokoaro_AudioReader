"use client";

import { useState, useEffect } from "react";
import { UploadCloud, Book, Play, Search, Bell, User, Server, Loader2 } from "lucide-react";
import { useRouter } from "next/navigation";

const getApiUrl = (path: string) => {
  const baseUrl = process.env.NEXT_PUBLIC_API_URL || "";
  if (baseUrl) {
    const cleanBaseUrl = baseUrl.replace(/\/$/, "");
    return `${cleanBaseUrl}${path}`;
  }
  if (typeof window !== "undefined") {
    return `http://${window.location.hostname}:8000${path}`;
  }
  return `http://localhost:8000${path}`;
};

export default function LibraryPage() {
  const router = useRouter();
  const [books, setBooks] = useState<any[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isUploading, setIsUploading] = useState(false);
  const [serverUrl, setServerUrl] = useState("");
  const [configStatus, setConfigStatus] = useState<"idle" | "saving" | "saved" | "error">("idle");

  // Fetch local configuration and library books
  useEffect(() => {
    const fetchInitialData = async () => {
      try {
        const configRes = await fetch(getApiUrl("/api/config"));
        if (configRes.ok) {
          const config = await configRes.json();
          setServerUrl(config.kaggle_ngrok_url || "");
        }
        
        await fetchBooks();
      } catch (err) {
        console.error("Failed to fetch initial data:", err);
      } finally {
        setIsLoading(false);
      }
    };
    fetchInitialData();
  }, []);

  const fetchBooks = async () => {
    try {
      const res = await fetch(getApiUrl("/api/books"));
      if (res.ok) {
        const data = await res.json();
        // API returns { books: ["filename.epub", ...] }
        const filenames: string[] = Array.isArray(data) ? data : (data.books ?? []);
        const mapped = filenames.map((filename: string) => {
          const nameWithoutExt = filename.replace(/\.(epub|pdf|txt)$/i, "");
          return {
            id: filename,
            title: nameWithoutExt.replace(/[-_]/g, " "),
            author: "Unknown Author",
            progress: 0,
          };
        });
        setBooks(mapped);
      }
    } catch (err) {
      console.error("Failed to fetch books:", err);
    }
  };

  const handleConfigUpdate = async (url: string) => {
    setServerUrl(url);
    setConfigStatus("saving");
    try {
      const res = await fetch(getApiUrl("/api/config"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kaggle_ngrok_url: url })
      });
      if (res.ok) {
        setConfigStatus("saved");
        setTimeout(() => setConfigStatus("idle"), 2000);
      } else {
        setConfigStatus("error");
      }
    } catch (err) {
      setConfigStatus("error");
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      setIsUploading(true);
      const formData = new FormData();
      formData.append("file", file);
      
      try {
        const res = await fetch(getApiUrl("/api/books/upload"), {
          method: "POST",
          body: formData,
        });
        if (res.ok) {
          await fetchBooks();
        }
      } catch (err) {
        console.error("Upload failed", err);
      } finally {
        setIsUploading(false);
      }
    }
  };

  return (
    <div className="min-h-screen bg-[var(--color-brand-bg)] text-[var(--color-brand-text)] font-sans">
      {/* Top Navbar */}
      <nav className="flex items-center justify-between px-8 py-4 bg-[var(--color-brand-bg)] border-b border-[var(--color-brand-border)]/40 sticky top-0 z-50">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 bg-black rounded-lg flex items-center justify-center">
            <span className="text-white font-bold font-serif italic text-lg">E</span>
          </div>
          <span className="font-semibold text-lg tracking-tight">ElevenReader UI</span>
        </div>
        
        <div className="hidden md:flex items-center gap-8 font-medium text-[var(--color-brand-text-muted)]">
          <a href="#" className="text-black transition">My Library</a>
          <a href="#" className="hover:text-black transition">Discover</a>
          <a href="#" className="hover:text-black transition">Audiobooks</a>
        </div>

        <div className="flex items-center gap-5 text-[var(--color-brand-text-muted)]">
          <button className="hover:text-black transition"><Search size={20} /></button>
          <button className="hover:text-black transition"><Bell size={20} /></button>
          <button className="w-8 h-8 rounded-full bg-[var(--color-brand-border)]/40 flex items-center justify-center hover:bg-black hover:text-white transition">
            <User size={16} />
          </button>
        </div>
      </nav>

      <div className="max-w-6xl mx-auto px-8 py-12">
        <h1 className="text-4xl font-semibold tracking-tight mb-10">Welcome back</h1>

        {/* Server Connection Zone */}
        <div className="bg-[#F5F3F1] border border-black/5 rounded-2xl p-6 mb-10 flex flex-col md:flex-row items-center justify-between gap-6 shadow-sm">
          <div className="flex-1 flex items-start gap-4">
            <div className="w-10 h-10 rounded-full bg-white flex items-center justify-center shadow-sm shrink-0">
              <Server size={20} className="text-black" />
            </div>
            <div>
              <h3 className="font-semibold text-lg mb-1 tracking-tight">AI Server Connection</h3>
              <p className="text-[var(--color-brand-text-muted)] text-[14px]">Paste your Kaggle Ngrok WebSocket URL to connect the local proxy. Leave blank for local inference.</p>
            </div>
          </div>
          <div className="flex items-center gap-3 w-full md:w-[450px]">
            <input 
              type="text" 
              placeholder="ws://your-ngrok-url.ngrok-free.app"
              className="flex-1 bg-white border border-black/10 rounded-xl px-4 py-3 text-[14px] font-mono outline-none focus:border-black transition"
              value={serverUrl}
              onChange={(e) => setServerUrl(e.target.value)}
              onBlur={() => handleConfigUpdate(serverUrl)}
            />
            <div className={`w-3 h-3 rounded-full shrink-0 transition-colors ${
              configStatus === "saving" ? "bg-yellow-400" :
              configStatus === "error" ? "bg-red-500" :
              serverUrl.includes("ws://") || serverUrl.includes("wss://") ? "bg-green-500 shadow-[0_0_8px_rgba(34,197,94,0.5)]" : "bg-gray-300"
            }`} title="Connection Status"></div>
          </div>
        </div>

        {/* Upload Zone */}
        <div className="border border-dashed border-[var(--color-brand-border)] rounded-3xl p-16 text-center bg-[var(--color-brand-bg-alt)] mb-16 transition hover:bg-black/[0.02]">
          {isUploading ? (
            <Loader2 className="mx-auto text-[var(--color-brand-text-muted)] mb-5 animate-spin" size={40} strokeWidth={1.5} />
          ) : (
            <UploadCloud className="mx-auto text-[var(--color-brand-text-muted)] mb-5" size={40} strokeWidth={1.5} />
          )}
          
          <h2 className="text-xl font-medium mb-2">{isUploading ? "Uploading..." : "Import your books"}</h2>
          <p className="text-[var(--color-brand-text-muted)] mb-8 max-w-md mx-auto">
            Upload your EPUB, PDF, or text files to listen with human-like AI voices.
          </p>
          <label className={`bg-black text-white font-medium py-3 px-8 rounded-full cursor-pointer transition shadow-sm inline-block ${isUploading ? 'opacity-50 pointer-events-none' : 'hover:bg-black/80'}`}>
            Choose Files
            <input type="file" className="hidden" accept=".epub,.pdf,.txt" onChange={handleFileUpload} disabled={isUploading} />
          </label>
        </div>

        {/* Library Catalog */}
        <div className="flex items-center justify-between mb-8">
          <h2 className="text-2xl font-semibold tracking-tight">Continue Reading</h2>
          <button className="text-sm font-medium text-[var(--color-brand-text-muted)] hover:text-black transition">View all</button>
        </div>
        
        {isLoading ? (
          <div className="flex justify-center items-center py-20">
            <Loader2 className="animate-spin text-black/20" size={32} />
          </div>
        ) : books.length === 0 ? (
          <div className="text-center py-10 text-[var(--color-brand-text-muted)] border rounded-2xl bg-white/50">
            No books in library. Upload one above!
          </div>
        ) : (
          <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-5 gap-6">
            {books.map((book) => (
              <div key={book.id} className="group relative cursor-pointer" onClick={() => router.push(`/read/${book.id}`)}>
                {/* Book Cover */}
                <div className="aspect-[2/3] bg-[#E8E6E1] dark:bg-zinc-800 rounded-2xl overflow-hidden shadow-sm group-hover:shadow-md transition-shadow relative flex items-center justify-center border border-black/5">
                  <Book className="text-black/10 dark:text-white/10" size={64} />
                  
                  {/* Play FAB overlay */}
                  <div className="absolute inset-0 bg-black/5 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center">
                    <div className="bg-white/90 backdrop-blur-sm text-black p-4 rounded-full shadow-lg transform translate-y-4 group-hover:translate-y-0 transition-transform">
                      <Play size={24} className="ml-1" fill="currentColor" />
                    </div>
                  </div>
                </div>
                
                {/* Book Metadata */}
                <div className="mt-4 px-1">
                  <h3 className="font-semibold text-[15px] leading-tight line-clamp-1 group-hover:text-black/80 transition-colors" title={book.title}>{book.title}</h3>
                  <p className="text-sm text-[var(--color-brand-text-muted)] mt-1">{book.author}</p>
                  
                  {book.progress > 0 && (
                    <div className="mt-3 bg-[var(--color-brand-border)]/50 h-1 rounded-full overflow-hidden">
                      <div className="bg-black h-full rounded-full" style={{ width: `${book.progress}%` }}></div>
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
