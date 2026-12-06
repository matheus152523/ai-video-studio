import { type FormEvent, useCallback, useEffect, useState } from "react";

type Project = {
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
};

type Media = {
  id: string;
  project_id: string;
  original_name: string;
  size_bytes: number;
  sha256: string;
  duration_seconds: number;
  width: number;
  height: number;
  video_codec: string;
  audio_codec: string | null;
  imported_at: string;
};

const API = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8765/api/v1";

async function errorMessage(response: Response, fallback: string) {
  const payload = await response.json().catch(() => ({}));
  return typeof payload.detail === "string" ? payload.detail : fallback;
}

function formatDuration(seconds: number) {
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const remainder = total % 60;
  return hours
    ? `${hours}:${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`
    : `${minutes}:${String(remainder).padStart(2, "0")}`;
}

function formatBytes(bytes: number) {
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(unit ? 1 : 0)} ${units[unit]}`;
}

export default function App() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [apiError, setApiError] = useState("");
  const [connection, setConnection] = useState<"checking" | "online" | "offline">("checking");
  const [activeProject, setActiveProject] = useState<Project | null>(null);
  const [media, setMedia] = useState<Media[]>([]);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);

  const refresh = useCallback(async () => {
    setConnection("checking");
    try {
      const response = await fetch(`${API}/projects`);
      if (!response.ok) throw new Error(await errorMessage(response, "A API local não respondeu corretamente."));
      const result: Project[] = await response.json();
      setProjects(result);
      setApiError("");
      setConnection("online");
      setActiveProject((current) => current ? result.find((item) => item.id === current.id) ?? null : null);
    } catch {
      setApiError("API local indisponível. Inicie o serviço para acessar seus projetos.");
      setConnection("offline");
    }
  }, []);

  const refreshMedia = useCallback(async (projectId: string) => {
    const response = await fetch(`${API}/projects/${projectId}/media`);
    if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível carregar a mídia."));
    setMedia(await response.json());
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function createProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleanName = name.trim();
    if (!cleanName || busy) return;
    setBusy(true);
    try {
      const response = await fetch(`${API}/projects`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: cleanName }),
      });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível criar o projeto."));
      setName("");
      await refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao criar projeto.");
      setConnection("offline");
    } finally {
      setBusy(false);
    }
  }

  async function openProject(project: Project) {
    setActiveProject(project);
    setMedia([]);
    setApiError("");
    try {
      await refreshMedia(project.id);
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao abrir projeto.");
    }
  }

  async function renameProject(project: Project) {
    const nextName = window.prompt("Novo nome do projeto", project.name)?.trim();
    if (!nextName || nextName === project.name) return;
    try {
      const response = await fetch(`${API}/projects/${project.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: nextName }),
      });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível renomear o projeto."));
      await refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao renomear projeto.");
      setConnection("offline");
    }
  }

  async function deleteProject(project: Project) {
    if (!window.confirm(`Excluir o projeto “${project.name}” e a mídia importada? Essa ação não pode ser desfeita.`)) return;
    try {
      const response = await fetch(`${API}/projects/${project.id}`, { method: "DELETE" });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível excluir o projeto."));
      if (activeProject?.id === project.id) {
        setActiveProject(null);
        setMedia([]);
      }
      await refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao excluir projeto.");
      setConnection("offline");
    }
  }

  async function importVideo(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedFile || !activeProject || importing) return;
    setImporting(true);
    setApiError("");
    try {
      const form = new FormData();
      form.append("file", selectedFile);
      const response = await fetch(`${API}/projects/${activeProject.id}/media`, {
        method: "POST",
        body: form,
      });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível importar o vídeo."));
      setSelectedFile(null);
      await refreshMedia(activeProject.id);
      await refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao importar vídeo.");
    } finally {
      setImporting(false);
    }
  }

  const connectionLabel = {
    checking: "Verificando API…",
    online: "API conectada",
    offline: "API desconectada",
  }[connection];

  return (
    <div className="app-shell">
      <aside className="sidebar" aria-label="Navegação principal">
        <a className="brand" href="#overview" aria-label="AI Video Studio, início">
          <span className="brand-mark" aria-hidden="true">AV</span>
          <span>AI Video Studio</span>
        </a>
        <nav>
          <a className="nav-link active" href="#overview" aria-current="page">Visão geral</a>
          <a className="nav-link" href="#library">Biblioteca</a>
        </nav>
      </aside>

      <main className="main-content" id="overview">
        <header className="topbar">
          <div>
            <p className="eyebrow">ESTÚDIO LOCAL</p>
            <h1>Seus projetos</h1>
          </div>
          <span className={`connection ${connection}`} role="status">
            <span className="status-dot" aria-hidden="true" />
            {connectionLabel}
          </span>
        </header>

        {apiError && <div className="notice" role="alert">{apiError}</div>}

        <section className="create-panel" aria-labelledby="create-title">
          <div>
            <p className="eyebrow">COMECE POR AQUI</p>
            <h2 id="create-title">Crie um espaço para seu próximo corte</h2>
            <p>Projetos e arquivos ficam neste dispositivo. A mídia é analisada localmente por FFmpeg.</p>
          </div>
          <form className="create-form" onSubmit={createProject}>
            <label htmlFor="project-name">Nome do projeto</label>
            <div className="form-row">
              <input
                id="project-name"
                value={name}
                onChange={(event) => setName(event.target.value)}
                maxLength={120}
                placeholder="Ex.: Episódio de estreia"
                required
              />
              <button className="button primary" type="submit" disabled={busy || !name.trim()}>
                {busy ? "Criando…" : "Novo projeto"}
              </button>
            </div>
          </form>
        </section>

        <section className="project-section" id="library" aria-labelledby="project-list-title">
          <div className="section-heading">
            <div>
              <p className="eyebrow">BIBLIOTECA LOCAL</p>
              <h2 id="project-list-title">Projetos recentes</h2>
            </div>
            <button className="button quiet" type="button" onClick={() => void refresh()}>Atualizar</button>
          </div>

          {connection === "checking" && projects.length === 0 ? (
            <div className="empty-state" role="status"><p>Carregando projetos locais…</p></div>
          ) : projects.length === 0 ? (
            <div className="empty-state">
              <div className="empty-icon" aria-hidden="true">＋</div>
              <h3>Nenhum projeto por enquanto</h3>
              <p>Crie um projeto acima. A biblioteca mostra somente os dados salvos neste dispositivo.</p>
            </div>
          ) : (
            <ul className="project-list">
              {projects.map((project) => (
                <li className={`project-card ${activeProject?.id === project.id ? "selected" : ""}`} key={project.id}>
                  <div className="project-icon" aria-hidden="true">▶</div>
                  <div className="project-meta">
                    <h3>{project.name}</h3>
                    <p>Projeto local · atualizado {new Date(project.updated_at).toLocaleString()}</p>
                  </div>
                  <div className="project-actions">
                    <button className="button quiet" type="button" onClick={() => void openProject(project)}>Abrir</button>
                    <button className="button quiet" type="button" onClick={() => void renameProject(project)}>Renomear</button>
                    <button className="button danger-quiet" type="button" onClick={() => void deleteProject(project)}>Excluir</button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        {activeProject && (
          <section className="media-panel" aria-labelledby="media-title">
            <div className="section-heading">
              <div>
                <p className="eyebrow">PROJETO</p>
                <h2 id="media-title">{activeProject.name}</h2>
              </div>
              <button className="button quiet" type="button" onClick={() => setActiveProject(null)}>Fechar</button>
            </div>

            <form className="import-form" onSubmit={importVideo}>
              <label htmlFor="video-file">Importar arquivo de vídeo</label>
              <div className="form-row">
                <input
                  key={selectedFile?.name ?? "no-file"}
                  id="video-file"
                  type="file"
                  accept=".mp4,.mkv,.mov,.webm,.m4v,.avi,video/*"
                  onChange={(event) => setSelectedFile(event.target.files?.[0] ?? null)}
                />
                <button className="button primary" type="submit" disabled={!selectedFile || importing}>
                  {importing ? "Verificando e importando…" : "Importar vídeo"}
                </button>
              </div>
              <p>MP4, MKV, MOV, WebM, M4V ou AVI · até 5 GiB · requer FFmpeg com ffprobe instalado.</p>
            </form>

            <div className="media-list" aria-live="polite">
              {media.length === 0 ? (
                <div className="empty-state compact"><p>Nenhum vídeo importado neste projeto.</p></div>
              ) : (
                <ul className="project-list">
                  {media.map((item) => (
                    <li className="media-card" key={item.id}>
                      <div className="project-icon" aria-hidden="true">▶</div>
                      <div className="project-meta">
                        <h3>{item.original_name}</h3>
                        <p>{item.width} × {item.height} · {formatDuration(item.duration_seconds)} · {item.video_codec}{item.audio_codec ? ` / ${item.audio_codec}` : ""} · {formatBytes(item.size_bytes)}</p>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        )}
        <footer>Processamento local · sem projetos de demonstração</footer>
      </main>
    </div>
  );
}
