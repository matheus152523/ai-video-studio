import { type FormEvent, useCallback, useEffect, useState } from "react";

type Project = {
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
};

const API = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8765/api/v1";

export default function App() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [apiError, setApiError] = useState("");
  const [connection, setConnection] = useState<"checking" | "online" | "offline">("checking");

  const refresh = useCallback(async () => {
    setConnection("checking");
    try {
      const response = await fetch(`${API}/projects`);
      if (!response.ok) throw new Error("A API local não respondeu corretamente.");
      setProjects(await response.json());
      setApiError("");
      setConnection("online");
    } catch {
      setApiError("API local indisponível. Inicie o serviço para acessar seus projetos.");
      setConnection("offline");
    }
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
      if (!response.ok) throw new Error("Não foi possível criar o projeto.");
      setName("");
      await refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao criar projeto.");
      setConnection("offline");
    } finally {
      setBusy(false);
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
      if (!response.ok) throw new Error("Não foi possível renomear o projeto.");
      await refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao renomear projeto.");
      setConnection("offline");
    }
  }

  async function deleteProject(project: Project) {
    if (!window.confirm(`Excluir o projeto “${project.name}”? Essa ação não pode ser desfeita.`)) return;
    try {
      const response = await fetch(`${API}/projects/${project.id}`, { method: "DELETE" });
      if (!response.ok) throw new Error("Não foi possível excluir o projeto.");
      await refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao excluir projeto.");
      setConnection("offline");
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
          <span className={`connection ${connection === "offline" ? "offline" : ""}`} role="status">
            <span className="status-dot" aria-hidden="true" />
            {connectionLabel}
          </span>
        </header>

        {apiError && <div className="notice" role="alert">{apiError}</div>}

        <section className="create-panel" aria-labelledby="create-title">
          <div>
            <p className="eyebrow">COMECE POR AQUI</p>
            <h2 id="create-title">Crie um espaço para seu próximo corte</h2>
            <p>Seus projetos ficam neste dispositivo. A importação de mídia vem na próxima fase.</p>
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
                <li className="project-card" key={project.id}>
                  <div className="project-icon" aria-hidden="true">▶</div>
                  <div className="project-meta">
                    <h3>{project.name}</h3>
                    <p>Projeto local · atualizado {new Date(project.updated_at).toLocaleString()}</p>
                  </div>
                  <div className="project-actions">
                    <button className="button quiet" type="button" onClick={() => void renameProject(project)}>
                      Renomear
                    </button>
                    <button className="button danger-quiet" type="button" onClick={() => void deleteProject(project)}>
                      Excluir
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
        <footer>Processamento local · sem projetos de demonstração</footer>
      </main>
    </div>
  );
}
