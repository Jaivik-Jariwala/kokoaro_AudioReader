// Document Ingestion utility using epubjs and pdfjs-dist
// Note: In this MVP frontend implementation, actual parsing runs locally in the browser.
// For production, heavy parsing might be offloaded to a Web Worker or backend.

import ePub from "epubjs";
import * as pdfjsLib from "pdfjs-dist";

// Set worker for pdfjs (required)
pdfjsLib.GlobalWorkerOptions.workerSrc = `//cdnjs.cloudflare.com/ajax/libs/pdf.js/${pdfjsLib.version}/pdf.worker.min.js`;

export async function parseEpub(file: File): Promise<string[]> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = function(e) {
      if (!e.target?.result) return reject("No data");
      
      const book = ePub(e.target.result as ArrayBuffer);
      const paragraphs: string[] = [];
      
      book.ready.then(() => {
        // Here we would iterate through the spine and extract text
        // This is a simplified extraction for demonstration
        book.locations.generate(1600).then(() => {
          resolve(["Parsed EPUB paragraph 1...", "Parsed EPUB paragraph 2..."]);
        });
      });
    };
    reader.readAsArrayBuffer(file);
  });
}

export async function parsePdf(file: File): Promise<string[]> {
  const arrayBuffer = await file.arrayBuffer();
  const pdf = await pdfjsLib.getDocument({ data: arrayBuffer }).promise;
  
  const paragraphs: string[] = [];
  
  for (let i = 1; i <= pdf.numPages; i++) {
    const page = await pdf.getPage(i);
    const textContent = await page.getTextContent();
    
    // Simplistic reconstruction of paragraphs based on text items
    const textStr = textContent.items.map((item: any) => item.str).join(" ");
    
    // A real parser would detect headers/footers and reconstruct flowing paragraphs
    // by comparing vertical spacing (item.transform).
    if (textStr.trim()) {
        paragraphs.push(textStr);
    }
  }
  
  return paragraphs;
}
