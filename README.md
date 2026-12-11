# Winning Products · Amazon.fr

Appli mobile qui repère les produits gagnants d'Amazon.fr (demande forte, concurrence faible)
et calcule le **prix d'achat maximum** pour rester rentable.

**Appli :** https://djoe555.github.io/winning-products/
(sur iPhone : Safari › Partager › « Sur l'écran d'accueil » pour l'installer comme une appli)

## Comment ça marche

- `finder.py` interroge **Keepa** (fournisseur légal de données Amazon, pas de scraping),
  filtre, note chaque produit sur 100 et calcule les marges → `data/latest.json` et `data/latest.csv`.
- `.github/workflows/analyse.yml` lance l'analyse **chaque lundi**, ou à la main
  (Actions › Analyse › Run workflow, avec tes catégories), puis publie l'appli sur GitHub Pages.
- `index.html` : l'appli (filtres, tri, fiche détaillée avec le calcul de marge), utilisable hors ligne.

## Mise en route

1. **Settings › Pages › Source : GitHub Actions**.
2. Abonnement API sur https://keepa.com/#!api, puis **Settings › Secrets and variables › Actions ›
   New repository secret** : `KEEPA_API_KEY`. Sans clé, l'appli affiche des données de démonstration.
3. **Actions › Analyse › Run workflow**.

Réglages (filtres, frais, marge visée, poids du score) : `config.json`.
En local : `pip install -r requirements.txt`, `python finder.py --demo`, puis `python -m http.server` et ouvrir http://localhost:8000.

## Règles

Ne copie ni photos ni textes, ne vends aucun produit de marque : trouve l'équivalent générique chez un fabricant,
vends-le sous ta marque. Produits non alimentaires dans l'UE : règlement GPSR, marquage CE selon la catégorie.
Les frais sont des estimations : vérifie avec le calculateur FBA d'Amazon Seller Central.
