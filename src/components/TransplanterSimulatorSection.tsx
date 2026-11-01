import React from "react";
import { ExternalLink, Play, Sparkles } from "lucide-react";
import FadeIn from "./FadeIn";
import { useLanguage } from "../contexts/LanguageContext";

export default function TransplanterSimulatorSection() {
  const { language } = useLanguage();
  const simulatorUrl = "https://ricenurserycenter.mekongsinsup.com/simulator.html";
  const simulatorImageSrc = "/assets/aistudio/051f631b-0298-402c-96b7-b5db6febfd9b_8c7d0447.png";

  const isTh = language === "th" || language === "la";

  return (
    <section 
      id="simulator" 
      className="relative w-full bg-[#FAFCF8] p-0 m-0 overflow-hidden flex flex-col justify-center items-center"
    >
      <div className="w-full relative z-10 flex-grow flex items-center justify-center">
        <FadeIn className="w-full">
          <a
            href={simulatorUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="group block relative w-full overflow-hidden cursor-pointer focus:outline-none"
            title={isTh ? "คลิกเพื่อเปิดเกมจำลองการขับรถดำนา (Simulator)" : "Click to launch Rice Transplanter Simulator"}
          >
            {/* Full-width Edge-to-Edge Image matching Page 1 */}
            <img 
              src={simulatorImageSrc}
              alt="Rice Transplanter Simulator - เกมจำลองการขับรถดำนา ศูนย์เพาะกล้าข้าวนครพนม"
              className="w-full h-auto block object-cover object-center group-hover:scale-[1.008] transition-transform duration-700 ease-out"
              loading="eager"
            />

            {/* Subtle Interactive Hover Overlay */}
            <div className="absolute inset-0 bg-emerald-950/0 group-hover:bg-emerald-950/15 transition-colors duration-300 pointer-events-none" />

            {/* Floating Quick Action Button on Top-Right */}
            <div className="absolute top-3 right-3 sm:top-6 sm:right-6 z-20 pointer-events-none">
              <div className="flex items-center gap-2 bg-black/75 backdrop-blur-md text-white text-[10px] sm:text-xs md:text-sm font-bold px-3 py-1.5 sm:px-4 sm:py-2.5 rounded-full border border-white/20 shadow-xl group-hover:bg-emerald-600 group-hover:border-emerald-300 transition-all duration-300">
                <span className="w-2 sm:w-2.5 h-2 sm:h-2.5 rounded-full bg-emerald-400 group-hover:bg-white animate-ping inline-block" />
                <span>{isTh ? "คลิกเพื่อเล่นจำลองการขับรถดำนา" : "Click to Play Simulator"}</span>
                <ExternalLink className="w-3.5 h-3.5 sm:w-4 sm:h-4 text-emerald-300 group-hover:text-white" />
              </div>
            </div>

            {/* Floating Action Button on Bottom-Right */}
            <div className="absolute bottom-3 right-3 sm:bottom-6 sm:right-6 z-20 pointer-events-none">
              <div className="flex items-center gap-2 sm:gap-2.5 px-3.5 py-2 sm:px-5 sm:py-3 bg-gradient-to-r from-emerald-500 via-green-500 to-emerald-600 group-hover:from-emerald-400 group-hover:to-green-400 text-slate-950 font-black rounded-xl sm:rounded-2xl text-[11px] sm:text-sm md:text-base shadow-2xl group-hover:scale-105 transition-all duration-300 border border-white/30">
                <Play className="w-4 h-4 sm:w-5 sm:h-5 fill-slate-950" />
                <span>{isTh ? "เริ่มจำลองการขับรถดำนา (Simulator)" : "Start Simulator"}</span>
                <Sparkles className="w-3.5 h-3.5 sm:w-4 sm:h-4 text-amber-900" />
              </div>
            </div>
          </a>
        </FadeIn>
      </div>
    </section>
  );
}
