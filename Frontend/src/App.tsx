import { useEffect, useState } from "react";
import { Helmet } from "react-helmet-async";

import Layout from "@components/Layout";
import ErrorBoundary from "@components/ErrorBoundary";
import Chat from "@components/Chat";
import DatasetUploader from "@components/FileUploader";
import { NotificationProvider } from "./contexts/NotificationContext";
import { getFullTitle } from "./config/appConfig";
import type { ActiveCollection } from "./types/rag";

const INSTITUTIONAL_META = {
  TITLE: "Construccion de Aplicaciones con LLM - MISO Uniandes",
  DESCRIPTION:
    "Proyecto del curso de Construccion de Aplicaciones basadas en Grandes Modelos de Lenguaje - Maestria en Ingenieria de Software, Universidad de los Andes",
  KEYWORDS:
    "LLM, inteligencia artificial, rag, analytics, faiss, pandas, MISO, Universidad de los Andes",
  AUTHOR: "MISO - Universidad de los Andes",
  OG_URL: "https://uniandes.edu.co",
};

type TabKey = "chat" | "uploader";
const ACTIVE_COLLECTION_KEY = "active_collection_metadata";

function App() {
  const [tab, setTab] = useState<TabKey>("chat");
  const [activeCollection, setActiveCollection] = useState<ActiveCollection | null>(null);

  useEffect(() => {
    try {
      localStorage.removeItem(ACTIVE_COLLECTION_KEY);
    } catch {
      // ignore local storage failures in the MVP
    }
  }, []);

  return (
    <>
      <Helmet>
        <title>{getFullTitle()}</title>
        <meta name="description" content={INSTITUTIONAL_META.DESCRIPTION} />
        <meta name="keywords" content={INSTITUTIONAL_META.KEYWORDS} />
        <meta name="author" content={INSTITUTIONAL_META.AUTHOR} />
        <meta property="og:title" content={getFullTitle()} />
        <meta property="og:description" content={INSTITUTIONAL_META.DESCRIPTION} />
        <meta property="og:type" content="website" />
        <meta property="og:url" content={INSTITUTIONAL_META.OG_URL} />
        <meta name="twitter:card" content="summary_large_image" />
        <meta name="twitter:title" content={getFullTitle()} />
        <meta name="twitter:description" content={INSTITUTIONAL_META.DESCRIPTION} />
        <meta name="theme-color" content="#FF441F" />
        <meta name="msapplication-TileColor" content="#FF441F" />
      </Helmet>

      <NotificationProvider>
        <ErrorBoundary>
          <Layout tab={tab} setTab={setTab}>
            <div className="mx-auto max-w-5xl min-h-[70vh]">
              <div className={`rounded-xl bg-white ${tab === "chat" ? "" : "hidden"}`}>
                <Chat
                  activeCollection={activeCollection}
                  onForgetCollection={() => setActiveCollection(null)}
                />
              </div>

              {tab === "uploader" && (
                <div>
                  <DatasetUploader
                    activeCollection={activeCollection}
                    onCollectionLoaded={(collection) => {
                      setActiveCollection(collection);
                      setTab("chat");
                    }}
                  />
                </div>
              )}
            </div>
          </Layout>
        </ErrorBoundary>
      </NotificationProvider>
    </>
  );
}

export default App;
