import Link from "next/link";
import ClipMaker from "@/components/ClipMaker";

const steps = [
  { number: "01", title: "Importez votre vidéo", text: "Choisissez un fichier vidéo depuis votre téléphone ou votre ordinateur." },
  { number: "02", title: "Choisissez un passage", text: "Définissez les temps de début et de fin, puis le format adapté à votre réseau." },
  { number: "03", title: "Téléchargez votre clip", text: "Le moteur FFmpeg génère un fichier MP4 recadré, prêt à être partagé." },
];

export default function Home() {
  return (
    <main>
      <header className="topbar">
        <Link href="/" className="brand"><span className="brand-mark">C</span> clipstudio<span className="brand-ai">AI</span></Link>
        <nav aria-label="Navigation principale">
          <a href="#outil">Créer un clip</a>
          <a href="#fonctionnement">Comment ça marche</a>
          <Link href="/a-propos">À propos</Link>
        </nav>
        <a className="nav-cta" href="#outil">Essayer gratuitement <span aria-hidden="true">↗</span></a>
      </header>

      <section className="hero">
        <div className="hero-copy">
          <div className="eyebrow"><span className="pulse" /> LE STUDIO VIDÉO QUI VA À L’ESSENTIEL</div>
          <h1>Vos longues vidéos.<br /><span>Des moments qui comptent.</span></h1>
          <p className="hero-text">Créez des clips verticaux à partir de vos vidéos, simplement. Importez, choisissez un passage, exportez.</p>
          <a className="primary-button" href="#outil">Créer mon premier clip <span aria-hidden="true">→</span></a>
          <p className="hero-note"><span aria-hidden="true">✓</span> Gratuit pour commencer <span className="dot-separator">·</span> Vos fichiers sont supprimés sous 24 h</p>
          <div className="platforms" aria-label="Formats vidéo proposés">
            <span>FORMAT VERTICAL</span><b>9:16</b><i /> <span>CARRÉ</span><b>1:1</b><i /> <span>PAYSAGE</span><b>16:9</b>
          </div>
        </div>
        <div className="hero-art" aria-hidden="true">
          <div className="art-glow" />
          <div className="video-card card-back"><div className="card-sun" /><div className="card-hill hill-one" /><div className="card-hill hill-two" /></div>
          <div className="video-card card-front"><div className="portrait"><div className="portrait-head" /><div className="portrait-body" /><div className="portrait-light" /></div><div className="video-controls"><span>▶</span><i><b /></i><small>00:18</small></div></div>
          <div className="floating-tag"><span className="tag-dot" /> PRÊT À PUBLIER</div>
          <div className="art-caption">FAITES COURT.<br /><span>MARQUEZ LES ESPRITS.</span></div>
        </div>
      </section>

      <section className="trust-strip" aria-label="Fonctionnalités disponibles">
        <p>VOTRE STUDIO DE CRÉATION, EN TOUTE SIMPLICITÉ</p>
        <div><span><b>↗</b> Recadrage FFmpeg</span><span><b>◷</b> Passage au choix</span><span><b>↓</b> Export MP4</span><span><b>◇</b> 3 formats disponibles</span></div>
      </section>

      <section className="tool-section" id="outil">
        <div className="section-heading">
          <div className="eyebrow">LE STUDIO</div>
          <h2>Un clip, en quelques étapes.</h2>
          <p>Le traitement vidéo fonctionne sur le serveur avec FFmpeg. Déposez une vidéo que vous êtes autorisé à utiliser.</p>
        </div>
        <ClipMaker />
      </section>

      <section className="steps-section" id="fonctionnement">
        <div className="eyebrow">SIMPLE COMME BONJOUR</div>
        <h2>Du fichier au format vertical.</h2>
        <div className="steps-grid">
          {steps.map((step) => <article className="step" key={step.number}><span>{step.number}</span><h3>{step.title}</h3><p>{step.text}</p></article>)}
        </div>
      </section>

      <footer><Link href="/" className="brand"><span className="brand-mark">C</span> clipstudio<span className="brand-ai">AI</span></Link><p>Une première version honnête, pensée pour créer vos clips.</p><Link href="/a-propos">À propos du projet</Link></footer>
    </main>
  );
}
