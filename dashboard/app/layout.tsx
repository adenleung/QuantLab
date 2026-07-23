import type {Metadata} from "next";
import {Suspense} from "react";
import "./globals.css";
import "./enhancements.css";
import "./design-v2.css";
import {Shell} from "@/components/Shell";
export const metadata:Metadata={title:"QuantLab Research Monitor",description:"Research and simulation monitoring only"};
export default function RootLayout({children}:{children:React.ReactNode}){return <html lang="en"><body><Suspense fallback={<main className="loading-shell">Loading research monitor…</main>}><Shell>{children}</Shell></Suspense></body></html>}
