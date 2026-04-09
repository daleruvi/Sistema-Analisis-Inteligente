/**
 * @fileoverview Header Component
 * 
 * Cabecera principal de la aplicación con navegación entre pestañas.
 * Incluye el título de la aplicación, botones de navegación y el centro de notificaciones.
 * Utiliza animaciones de Framer Motion para transiciones suaves.
 * 
 * @author Universidad de los Andes
 * @version 1.0.0
 */

import { motion } from 'framer-motion';
import { useRef, useEffect, useState } from 'react';
import NotificationCenter from './NotificationCenter';
import { getFullTitle } from '../config/appConfig';

type HeaderProps = {
  tab: 'chat' | 'uploader';
  setTab: (tab: 'chat' | 'uploader') => void;
};

/**
 * Cabecera de la aplicación
 * 
 * Funcionalidades principales:
 * - Navegación entre pestañas (Chat y Cargar Documentos)
 * - Título dinámico de la aplicación
 * - Centro de notificaciones integrado
 * - Diseño responsivo y fijo en la parte superior
 * - Animaciones de entrada y transiciones suaves
 * - Estilo consistente con la identidad visual del proyecto
 * 
 * @param tab - Pestaña actualmente activa
 * @param setTab - Función para cambiar la pestaña activa
 * @returns JSX.Element
 */
const Header = ({ tab, setTab }: HeaderProps) => {
  const chatRef = useRef<HTMLButtonElement>(null);
  const uploaderRef = useRef<HTMLButtonElement>(null);
  const [sliderStyle, setSliderStyle] = useState({ width: 0, x: 0 });

  useEffect(() => {
    const updateSlider = () => {
      if (tab === 'chat' && chatRef.current) {
        setSliderStyle({
          width: chatRef.current.offsetWidth,
          x: 0,
        });
      } else if (tab === 'uploader' && uploaderRef.current && chatRef.current) {
        setSliderStyle({
          width: uploaderRef.current.offsetWidth,
          x: chatRef.current.offsetWidth + 4, // +4 for gap
        });
      }
    };

    updateSlider();
    window.addEventListener('resize', updateSlider);
    return () => window.removeEventListener('resize', updateSlider);
  }, [tab]);

  return (
    <motion.header
      initial={{ y: -100 }}
      animate={{ y: 0 }}
      className="fixed top-0 left-0 right-0 z-50 border-b border-primary-600/20 bg-primary-500 text-white shadow-primary transition-all duration-300"
    >
      <div className="container-custom">
        <div className="flex items-center justify-between gap-4 py-5">
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-[0.32em] text-primary-100">
              Rappi Operations AI
            </p>
            <p className="truncate text-lg font-semibold text-white md:text-xl">
              {getFullTitle()}
            </p>
          </div>

          <nav className="relative rounded-full bg-white/20 p-1 backdrop-blur-sm">
            <div className="relative flex gap-1">
              <motion.div
                className="absolute top-0 bottom-0 rounded-full bg-white"
                initial={false}
                animate={{
                  x: sliderStyle.x,
                  width: sliderStyle.width,
                }}
                transition={{
                  type: 'spring',
                  stiffness: 300,
                  damping: 30,
                }}
                style={{
                  boxShadow: '0 2px 8px rgba(0, 0, 0, 0.15)',
                }}
              />

              <button
                ref={chatRef}
                onClick={() => setTab('chat')}
                className={`relative z-10 rounded-full px-4 py-2 text-sm font-medium transition-colors duration-200 ${
                  tab === 'chat' ? 'text-primary-600' : 'text-white hover:text-white/90'
                }`}
              >
                Chat
              </button>

              <button
                ref={uploaderRef}
                onClick={() => setTab('uploader')}
                className={`relative z-10 whitespace-nowrap rounded-full px-4 py-2 text-sm font-medium transition-colors duration-200 ${
                  tab === 'uploader' ? 'text-primary-600' : 'text-white hover:text-white/90'
                }`}
              >
                Documentos
              </button>
            </div>
          </nav>

          <div className="flex items-center gap-4">
            <NotificationCenter />
          </div>
        </div>
      </div>
    </motion.header>
  );
};

export default Header;
