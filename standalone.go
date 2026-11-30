// Build with Go 1.25 or later: go build -o BLT standalone.go
package main

import (
	"crypto/rand"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"io/fs"
	"log"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"time"
)

//go:embed blt.html
var app []byte

type item struct {
	Path     string `json:"path"`
	Size     int64  `json:"size"`
	Modified int64  `json:"modified"`
}
type catalog struct {
	Name    string   `json:"name"`
	Files   []item   `json:"files"`
	Skipped []string `json:"skipped"`
}

func languageFolder(exe string) string {
	dir := filepath.Dir(exe)
	if runtime.GOOS == "darwin" && filepath.Base(dir) == "MacOS" {
		bundle := filepath.Dir(filepath.Dir(dir))
		if filepath.Ext(bundle) == ".app" {
			return filepath.Dir(bundle)
		}
	}
	return dir
}

func scan(root *os.Root, dir string) (catalog, error) {
	c := catalog{Name: filepath.Base(dir), Files: []item{}, Skipped: []string{}}
	err := fs.WalkDir(root.FS(), ".", func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			if path == "." {
				return err
			}
			c.Skipped = append(c.Skipped, path)
			return nil
		}
		if path == "." {
			return nil
		}
		ext := strings.ToLower(filepath.Ext(path))
		if strings.HasPrefix(d.Name(), ".") || (d.IsDir() && ext == ".app") {
			if d.IsDir() {
				return fs.SkipDir
			}
			return nil
		}
		if !d.Type().IsRegular() || (ext != ".json" && ext != ".wav") {
			return nil
		}
		info, err := d.Info()
		if err != nil {
			c.Skipped = append(c.Skipped, path)
			return nil
		}
		c.Files = append(c.Files, item{path, info.Size(), info.ModTime().UnixMilli()})
		return nil
	})
	return c, err
}

func openBrowser(url string) error {
	switch runtime.GOOS {
	case "darwin":
		return exec.Command("open", url).Run()
	case "windows":
		return exec.Command("rundll32", "url.dll,FileProtocolHandler", url).Start()
	default:
		return exec.Command("xdg-open", url).Start()
	}
}

func main() {
	dir := flag.String("dir", "", "language folder (defaults to the application's folder)")
	noBrowser := flag.Bool("no-browser", false, "print the local address without opening a browser")
	flag.Parse()
	if *dir == "" {
		exe, err := os.Executable()
		if err != nil {
			log.Fatal(err)
		}
		*dir = languageFolder(exe)
	}
	abs, err := filepath.Abs(*dir)
	if err != nil {
		log.Fatal(err)
	}
	root, err := os.OpenRoot(abs)
	if err != nil {
		log.Fatal(err)
	}
	defer root.Close()
	c, err := scan(root, abs)
	if err != nil {
		log.Fatal(err)
	}
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		log.Fatal(err)
	}
	var secret [24]byte
	if _, err = rand.Read(secret[:]); err != nil {
		log.Fatal(err)
	}
	host := listener.Addr().String()
	prefix := "/" + hex.EncodeToString(secret[:]) + "/"
	url := "http://" + host + prefix + "?folder=1"
	mux := http.NewServeMux()
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/" {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Write(app)
	})
	mux.HandleFunc("/manifest", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(c)
	})
	mux.HandleFunc("/files/", func(w http.ResponseWriter, r *http.Request) {
		i, err := strconv.Atoi(strings.TrimPrefix(r.URL.Path, "/files/"))
		if err != nil || i < 0 || i >= len(c.Files) {
			http.NotFound(w, r)
			return
		}
		entry := c.Files[i]
		f, err := root.Open(filepath.FromSlash(entry.Path))
		if err != nil {
			http.NotFound(w, r)
			return
		}
		defer f.Close()
		info, err := f.Stat()
		if err != nil || !info.Mode().IsRegular() || info.Size() != entry.Size || info.ModTime().UnixMilli() != entry.Modified {
			http.Error(w, "Source changed; reopen BLT", http.StatusConflict)
			return
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		http.ServeContent(w, r, info.Name(), info.ModTime(), f)
	})
	// Keep the server alive while at least one BLT page is open; allow time for reloads.
	var mu sync.Mutex
	tabs := 0
	last := time.Now()
	mux.HandleFunc("/session", func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		tabs++
		mu.Unlock()
		defer func() { mu.Lock(); tabs--; last = time.Now(); mu.Unlock() }()
		w.Header().Set("Content-Type", "text/event-stream")
		fmt.Fprint(w, ": open\n\n")
		w.(http.Flusher).Flush()
		<-r.Context().Done()
	})
	handler := http.StripPrefix(strings.TrimSuffix(prefix, "/"), mux)
	server := &http.Server{ReadHeaderTimeout: 10 * time.Second, Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Host != host || !strings.HasPrefix(r.URL.Path, prefix) || (r.Method != "GET" && r.Method != "HEAD") {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("X-Frame-Options", "DENY")
		handler.ServeHTTP(w, r)
	})}
	fmt.Println(url)
	if !*noBrowser {
		go func() {
			if err := openBrowser(url); err != nil {
				log.Print(err)
			}
		}()
	}
	go func() {
		for range time.Tick(15 * time.Second) {
			mu.Lock()
			idle := tabs == 0 && time.Since(last) > 2*time.Minute
			mu.Unlock()
			if idle {
				server.Close()
				return
			}
		}
	}()
	if err := server.Serve(listener); err != nil && err != http.ErrServerClosed {
		log.Fatal(err)
	}
}
