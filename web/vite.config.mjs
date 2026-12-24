import {defineConfig} from 'vite'
import tailwindcss from '@tailwindcss/vite'

const local = {host:'127.0.0.1', port:3004, open:false, strictPort:true, cors:false}

export default defineConfig({
  plugins: [tailwindcss()],
  server: {...local},
  preview: {...local},
  // Keep assets served by any previous checkout instance intact.
  build: {sourcemap:false, outDir:'dist-'+local.port}
})
